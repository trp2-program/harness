"""Takes an accepted order through its stages in the background and keeps order_status current (D17)."""

import asyncio
import json
import logging
import time
from datetime import UTC, datetime
from pathlib import Path

import yaml

from harness.build.builder import BuildError, write_module, write_plan
from harness.build.examiner import write_checks
from harness.build.gate import Gate
from harness.build.samples import (
    client_situation,
    guessed,
    known_answers,
    learned,
    probe,
    unknown_reads,
    with_examples,
    written_examples,
)
from harness.build.services import NOTES, service_tools
from harness.deploy.supervisor import release_folder, runtime_pin, vendor_runtime
from harness.discovery.interview import Interview
from harness.discovery.mold import Mold, amend_mold, write_mold
from harness.discovery.vocabulary import reading_for, with_evidence
from harness.records.ledger import Ledger
from harness.repos.git import GitError
from harness.repos.homes import HomeError
from harness.repos.product import ProductRepo
from harness.store import Store
from harness.verify.mutation import record
from harness.watch import file_failures, group_failures
from harness.world import PatientWorld
from runtime.world import WorldError

log = logging.getLogger("harness.pipeline")


class GateFailed(Exception):
    pass


def connect_factory(world: dict) -> PatientWorld:
    return PatientWorld(world["mcp_url"], world["factory_token"], timeout_s=30)


def next_version(version: str) -> str:
    major, minor, _ = (int(p) for p in version.split("."))
    return f"{major}.{minor + 1}.0"


class Pipeline:
    def __init__(
        self,
        store: Store,
        models,
        ledger: Ledger,
        workdir: Path,
        home,
        connect=connect_factory,
        traffic=None,
        supervisor=None,
        state_dir: Path | None = None,
        rounds: int = 6,
        candidates: int = 3,
        panel: int = 7,
        seats: list[str] | None = None,
        panel_wait_s: float = 300,
        change_wait_s: float = 150,
        records=None,
        mutants: int = 0,
    ):
        self.store = store
        self.models = models
        self.ledger = ledger
        self.workdir = workdir
        self.home = home
        self.connect = connect
        self.traffic = traffic
        self.supervisor = supervisor
        self.state_dir = state_dir or workdir.parent / "state"
        self.rounds = rounds
        self.seats = seats
        self.panel_wait_s = panel_wait_s
        self.change_wait_s = change_wait_s
        self.records = records
        self.mutants = mutants
        self._planting: set[asyncio.Task] = set()
        self.retry_wait_s = 3.0
        self._running: set[asyncio.Task] = set()
        self._live: dict[str, object] = {}
        self._known: dict[str, list[str]] = {}
        self.candidates = candidates
        self.panel = max(panel, candidates)

    def start(self, order: dict, again: bool = False) -> None:
        if "://" not in order["world"]["mcp_url"]:
            log.info("order %s has no real world (contract check); not worked on", order["order_id"])
            return
        work = self._new_product(order) if order["kind"] == "new_product" else self._change(order)
        work = self._if_open(order, work) if again else work
        task = asyncio.get_running_loop().create_task(self._guarded(order, work))
        self._running.add(task)
        task.add_done_callback(self._running.discard)

    async def _if_open(self, order: dict, work) -> None:
        """Work left over from before a restart is dropped when its run has ended."""
        try:
            await self.connect(order["world"]).call("view")
        except WorldError:
            work.close()
            raise
        await work

    async def settled(self) -> None:
        while self._running:
            await asyncio.gather(*self._running)

    async def planted(self) -> None:
        while self._planting:
            await asyncio.gather(*self._planting)

    async def watch(self, every_s: float = 300, quiet_s: float = 1200) -> None:
        while True:
            await asyncio.sleep(every_s)
            try:
                await self.watch_once(quiet_s)
            except Exception:  # noqa: BLE001 - watching never stops the harness
                log.exception("filing a shift's failures failed")

    async def watch_once(self, quiet_s: float = 1200) -> None:
        """D40: once a product's deliveries stop for a while, each version's failures are filed as issues."""
        if self._running:
            return
        deliveries = self.store.deliveries()
        last: dict[str, float] = {}
        for d in deliveries:
            last[d["product_id"]] = max(last.get(d["product_id"], 0.0), d["received_at"])
        for product_id in [p for p, at in last.items() if time.time() - at > quiet_s]:
            versions = {d["served_by_version"] for d in deliveries if d["product_id"] == product_id}
            for version in sorted(v for v in versions if v):
                seen = self.state_dir / "watch" / f"{product_id}-{version}.json"
                known = json.loads(seen.read_text(encoding="utf-8")) if seen.exists() else []
                if not set(group_failures(deliveries, product_id, version)) - set(known):
                    continue
                repo = await ProductRepo.open(self.home, product_id, self.workdir / product_id, "")
                filed = await file_failures(deliveries, repo, product_id, version, seen)
                if filed and not self.home.keeps_issues:
                    run_id = self.store.runs().get(product_id, "")
                    await repo.commit(f"File the failures of the {version} shift", None, run_id)

    def _plant_bugs(self, product_id: str, version: str, module: Path) -> None:
        """D23: after a release, bugs planted in its module show which the checks catch; never blocks it."""
        if not self.mutants:
            return
        folder, source = self.state_dir / "checks" / product_id / version, module.read_text(encoding="utf-8")

        async def plant():
            try:
                found = await record(source, folder, self.mutants)
                log.info("%s %s: the checks caught %s of %s planted bugs",
                         product_id, version, found["caught"], found["planted"])  # fmt: skip
            except Exception:  # noqa: BLE001 - a record that fails changes nothing live
                log.exception("planting bugs in %s %s failed", product_id, version)

        task = asyncio.get_running_loop().create_task(plant())
        self._planting.add(task)
        task.add_done_callback(self._planting.discard)

    async def _guarded(self, order: dict, work) -> None:
        try:
            await work
        except Exception as e:  # noqa: BLE001 - shown in order_status; other orders go on
            log.exception("order %s failed", order["order_id"])
            kept = self._live.get(order["product_id"])
            still = f"; version {kept.version} stays live" if kept else ""
            self._show(order, state="failed", note=f"{type(e).__name__}: {str(e)[:300]}{still}")

    async def _new_product(self, order: dict) -> None:
        repo, issue, mold = await self._specify(order)
        self._show(order, state="building", stage="plan",
                   note=f"spec ready: {len(mold.rules)} rules, {sum(r.default for r in mold.rules)} assumed, "
                   f"{len(mold.findings)} findings")  # fmt: skip
        sha = await self._build(order, repo, issue, mold, role="examine")
        await self._release(order, repo, mold.version, sha)
        self._plant_bugs(order["product_id"], mold.version, repo.path / "app" / "module.py")

    async def _change(self, order: dict) -> None:
        product_id, run_id = order["product_id"], order["run_id"]
        live = self._live.get(product_id)
        if live is None:
            raise RuntimeError(f"no live version of {product_id} to change")
        self.traffic.hold(product_id)
        try:
            await self._make_change(order, product_id, run_id, live)
        finally:
            self.traffic.release(product_id)

    async def _make_change(self, order: dict, product_id: str, run_id: str, live) -> None:
        self._show(order, state="building", stage="mold")
        repo = await ProductRepo.open(self.home, product_id, self.workdir / product_id, "")
        issue = await repo.open_issue(
            f"Change order {order['order_id']}", f"Run `{run_id}`.\n\n{order['request_text'] or ''}"
        )
        mold = Mold.model_validate(yaml.safe_load((repo.path / "mold" / "mold.yaml").read_text("utf-8")))
        # a change taken up again after a restart has its spec already; amending twice would stack the change
        if mold.version != next_version(live.version):
            with self.ledger.stage(product_id, "mold", run_id, self.models) as stage:
                mold = await amend_mold(
                    stage.models,
                    mold,
                    order["order_id"],
                    order["request_text"] or "",
                    next_version(live.version),
                )
                mold.save(repo.path / "mold" / "mold.yaml")
                stage.commit = await repo.commit("Update the spec for the change order", issue, run_id)
        previous = (repo.path / "app" / "module.py").read_text(encoding="utf-8")
        change = (
            f"The client changed the rules: {order['request_text']}. The rules above are the new ones. "
            "Where these newer words give more than an older cap on what is paid back, they win: "
            "add a bonus in full, after the cap, and do not cut the result to what was paid or to "
            "what remains on the line."
        )
        sha = await self._build(
            order, repo, issue, mold, role="examine_change", previous=previous, change=change
        )
        await self._release(order, repo, mold.version, sha)
        self._plant_bugs(product_id, mold.version, repo.path / "app" / "module.py")

    async def _specify(self, order: dict):
        product_id, run_id = order["product_id"], order["run_id"]
        self._show(order, state="discovering", stage="discover")
        repo, issue = await self._open_repo(order)
        written = repo.path / "mold" / "mold.yaml"
        if written.exists():
            # an order taken up again after a restart keeps the spec its finished interview gave
            return repo, issue, Mold.model_validate(yaml.safe_load(written.read_text(encoding="utf-8")))
        world = self.connect(order["world"])

        with self.ledger.stage(product_id, "discover", run_id, self.models) as stage:
            record = repo.path / "conversations" / f"{order['order_id']}.jsonl"
            talk = await Interview(
                world, stage.models, record, brief=order["request_text"], client_name=order["client_name"]
            ).run()
        talk.client_name = talk.client_name or order["client_name"] or ""
        talk.brief = talk.brief or order["request_text"] or ""

        self._show(order, stage="mold")
        with self.ledger.stage(product_id, "mold", run_id, self.models) as stage:
            mold = await write_mold(stage.models, talk, product_id)
            mold.save(repo.path / "mold" / "mold.yaml")
            stage.commit = await repo.commit("Add the spec from the client interviews", issue, run_id)
        return repo, issue, mold

    async def _build(self, order, repo, issue, mold, role, previous="", change="") -> str:
        """Write, check and fix the module until the gate passes; returns the commit that passed."""
        product_id, run_id = order["product_id"], order["run_id"]
        world = self.connect(order["world"])
        tools = service_tools(await world.list_tools())
        if mold.reading is None:
            with self.ledger.stage(product_id, "reading", run_id, self.models) as stage:
                mold.reading = await reading_for(stage.models, mold, tools)
            mold.save(repo.path / "mold" / "mold.yaml")
            log.info("%s reading adds %s", product_id, mold.reading or "nothing")
        extended = with_evidence(mold, mold.reading or {})
        if extended != mold.reading:
            mold.reading = extended
            mold.save(repo.path / "mold" / "mold.yaml")
        situation = None
        if unknown_reads(tools):
            # tools the service notes do not describe: learn their answers, so checks use this client's data
            with self.ledger.stage(product_id, "samples", run_id, self.models) as stage:
                today = order.get("virtual_now") or NOTES["virtual_now"]
                found = known_answers(
                    await probe(world, tools, today), learned(self.state_dir / "products", tools)
                )
                written = await written_examples(stage.models, mold, tools, found)
                tools = guessed(with_examples(tools, found), written)
                situation = await client_situation(stage.models, mold, tools, today)
        (repo.path / "app").mkdir(parents=True, exist_ok=True)
        (repo.path / "app" / "services.json").write_text(json.dumps(tools, indent=1), encoding="utf-8")
        (repo.path / "app" / "reading.json").write_text(json.dumps(mold.reading, indent=1), encoding="utf-8")

        async def plan():
            if previous:
                return [""]
            with self.ledger.stage(product_id, "plan", run_id, self.models) as stage:
                # each blind build plans with its own model, or they would share one plan's mistakes
                wanted = [
                    write_plan(stage.models, mold, tools, role=self._seat(i).replace("implement", "plan", 1))
                    for i in range(self.panel)
                ]
                written = await _by_deadline(wanted, self.panel_wait_s)
                good = [p for p in written if isinstance(p, str)]
                if not good:
                    raise written[0]
                return [p if isinstance(p, str) else good[i % len(good)] for i, p in enumerate(written)]

        async def examine():
            with self.ledger.stage(product_id, "examine", run_id, self.models) as stage:
                return await write_checks(stage.models, mold, tools, role=role, situation=situation)

        self._show(order, stage="plan")
        plans, checks = await asyncio.gather(plan(), examine())
        gate = Gate(self.models, mold, checks, self.state_dir / "checks" / product_id / mold.version)
        feedback = [change] if change else []
        best, fewest = None, None
        for attempt in range(1, self.rounds + 1):
            self._show(order, state="building", stage="implement", note=f"build round {attempt}")
            with self.ledger.stage(product_id, "implement", run_id, self.models) as stage:
                try:
                    source, failing, steps = await self._best_of(
                        gate, attempt, stage.models, mold, tools, previous, feedback, plans
                    )
                except BuildError as e:
                    log.warning("round %s wrote no usable module: %s", attempt, e)
                    continue
                if fewest is not None and failing > fewest:
                    log.info("round %s only made it worse; the earlier module stays the base", attempt)
                    continue
                fewest, plans = failing, [steps]
                if steps:
                    (repo.path / "app" / "plan.md").write_text(steps + "\n", encoding="utf-8")
                (repo.path / "app" / "module.py").write_text(source, encoding="utf-8", newline="\n")
                vendor_runtime(repo.path)
                (repo.path / "README.md").write_text(_readme(mold), encoding="utf-8", newline="\n")
                words = "Write" if attempt == 1 and not previous else "Revise"
                stage.commit = sha = await repo.commit(
                    f"{words} the decision module {mold.version}", issue, run_id
                )
            self._show(
                order, state="testing", stage="gate", note=f"{len(checks.checks)} checks, round {attempt}"
            )
            with self.ledger.stage(product_id, "gate", run_id, self.models) as stage:
                verdict = await gate.judge(repo.path / "app" / "module.py")
                stage.commit = sha
            if verdict.passed:
                if verdict.disputed:
                    lines = [
                        f"- {d['check_id']} {d['title']}: "
                        + ("the referee could not answer" if d.get("unsettled") else "the referee disagreed")
                        for d in verdict.disputed
                    ]
                    await repo.open_issue(f"Checks not settled for {mold.version}", "\n".join(lines))
                return sha
            if verdict.safe and (best is None or len(verdict.failures) < len(best[1].failures)):
                best = (source, verdict, attempt)
            hints = verdict.hints(mold)
            failed = sorted({r for f in verdict.failures for r in f.rule_ids})
            issue = await repo.open_issue(
                f"Gate round {attempt} failed for {mold.version}: {', '.join(failed) or 'module error'}",
                "What the builder was told:\n" + "\n".join(f"- {h}" for h in hints),
            )
            previous, feedback = source, hints
        if best is None:
            raise GateFailed(f"{mold.version} failed a safety check in every one of {self.rounds} rounds")
        return await self._release_safe(order, repo, issue, mold, source, *best)

    async def _best_of(
        self, gate, attempt, models, mold, tools, previous, feedback, plans
    ) -> tuple[str, int, str]:
        """Write several candidates at once; returns the one failing the fewest checks, how many, its plan."""
        wanted = self.panel if attempt == 1 else self.candidates
        role = self._seat if attempt == 1 else (lambda _i: "implement")
        builds = [
            write_module(models, mold, tools, previous, feedback, plans[i % len(plans)], role=role(i))
            for i in range(wanted)
        ]
        written = await _by_deadline(builds, self.change_wait_s if previous else self.panel_wait_s)
        sources = [w for w in written if isinstance(w, str)]
        used = [plans[i % len(plans)] for i, w in enumerate(written) if isinstance(w, str)]
        if not sources:
            raise written[0]
        folder = gate.folder / "candidates"
        folder.mkdir(parents=True, exist_ok=True)
        paths = []
        for i, source in enumerate(sources, 1):
            path = folder / f"round{attempt}-{i}.py"
            path.write_text(source, encoding="utf-8", newline="\n")
            paths.append(path)
        if attempt == 1 and len(paths) >= 3:
            await gate.convene(paths, models=[getattr(w, "model", "") for w in sources])
        ranks = await asyncio.gather(*(gate.rank(p) for p in paths))
        log.info("round %s candidates rank %s", attempt, ranks)
        chosen = min(range(len(sources)), key=ranks.__getitem__)
        return sources[chosen], ranks[chosen], used[chosen]

    def _seat(self, i: int) -> str:
        """The role seat i of the round-1 panel builds with (D57)."""
        return self.seats[i] if self.seats and i < len(self.seats) else "implement"

    async def _release_safe(self, order, repo, issue, mold, last, source, verdict, attempt) -> str:
        """D53: the safe round with the fewest failing rule checks goes out, its failures filed."""
        known = [f"{f.check_id} ({', '.join(f.rule_ids)}): {f.hint}" for f in verdict.failures]
        self._known[order["order_id"]] = known
        filed = await repo.open_issue(
            f"Released {mold.version} with {len(known)} rule checks failing",
            "Every safety check passed; these rule checks did not:\n" + "\n".join(f"- {k}" for k in known),
        )
        if source != last:
            (repo.path / "app" / "module.py").write_text(source, encoding="utf-8", newline="\n")
        subject = f"Release the decision module {mold.version} from round {attempt}"
        return await repo.commit(subject, filed, order["run_id"])

    async def _release(self, order: dict, repo: ProductRepo, version: str, sha: str) -> None:
        product_id = order["product_id"]
        self._show(order, state="deploying", stage="deploy")
        with self.ledger.stage(product_id, "deploy", order["run_id"], self.models) as stage:
            folder = release_folder(self.state_dir, product_id, version, repo.path)
            running = await self.supervisor.start(product_id, version, folder, order["world"])
            old = self._live.get(product_id)
            self.traffic.go_live(product_id, self.supervisor.handler(running))
            self._live[product_id] = running
            stage.commit = sha
        if old:
            asyncio.get_running_loop().create_task(self.supervisor.retire(old))
        if self.records:
            why = f"the release of {product_id} {version}"
            asyncio.get_running_loop().create_task(self.records.publish(order["run_id"], why))
        self.store.add_release(
            {
                "product_id": product_id,
                "version": version,
                "order_id": order["order_id"],
                "run_id": order["run_id"],
                "commit_sha": sha,
                "repo_url": repo.url,
                "folder": str(folder),
                "world": order["world"],
            }  # fmt: skip
        )
        world = self.connect(order["world"])
        with self.ledger.stage(product_id, "release", order["run_id"], self.models) as stage:
            stage.commit = sha
            if order["kind"] == "new_product":
                known = self._known.get(order["order_id"], [])
                notes = f"runtime pin {runtime_pin()}; module and mold in the repo"
                if known:
                    notes += f"; {len(known)} rule checks still failing, filed as issues"
                release = {"product_id": product_id, "version": version, "repo_url": repo.url,
                           "commit_sha": sha, "notes": notes}  # fmt: skip
                await world.call("mark_build_complete", order_id=order["order_id"], release=release)
            else:
                await world.call(
                    "report_change_live", order_id=order["order_id"], version=version, commit_sha=sha
                )
        self._show(order, state="live", stage="live", release=version, note=f"{version} live at {sha[:10]}")

    async def restore(self) -> None:
        """After a restart, bring back the last version of each product whose run can still be open."""
        await self.supervisor.clear_leftovers()
        latest = {r["product_id"]: r for r in self.store.releases()}
        now = datetime.now(UTC).isoformat()
        for product_id, r in latest.items():
            if (r["world"].get("expires_at") or now) < now:
                continue
            try:
                running = await self.supervisor.start(product_id, r["version"], Path(r["folder"]), r["world"])
            except Exception as e:  # noqa: BLE001 - one product failing must not stop the rest
                log.warning("could not bring back %s %s: %s", product_id, r["version"], e)
                continue
            self.traffic.go_live(product_id, self.supervisor.handler(running))
            self._live[product_id] = running
        self._resume(released=set(latest))

    def _resume(self, released: set[str]) -> None:
        """Take up orders that a failure or a stop left unfinished, while their world is still open."""
        now = datetime.now(UTC).isoformat()
        for order in self.store.unreleased_orders():
            expires = order["world"].get("expires_at") or ""
            product = order["product_id"]
            ready = product in self._live if order["kind"] == "change" else product not in released
            if ready and expires > now:
                log.info("taking up order %s again", order["order_id"])
                self.start(order, again=True)

    async def _open_repo(self, order: dict) -> tuple[ProductRepo, int]:
        """The product's repo and the issue this order is worked on under."""
        client, request = order["client_name"] or "the client", order["request_text"] or ""
        for attempt in range(4):
            try:
                path = self.workdir / order["product_id"]
                repo = await ProductRepo.open(self.home, order["product_id"], path, f"Built for {client}")
                body = f"Order `{order['order_id']}`, run `{order['run_id']}`.\n\n{request}"
                return repo, await repo.open_issue(f"Build the first version for {client}", body)
            except (HomeError, GitError) as e:
                if attempt == 3:
                    raise
                log.warning("product repo not ready (attempt %d): %s", attempt + 1, e)
                await asyncio.sleep(self.retry_wait_s * 2**attempt)

    def _show(self, order: dict, **fields) -> None:
        self.store.update_order(order["order_id"], **fields)


def _readme(mold: Mold) -> str:
    return (
        f"# {mold.client_name}: {mold.product_id}\n\n"
        "Made by the delivery harness. `mold/mold.yaml` is the spec, each rule traced to the interview in "
        "`conversations/` or marked as a default. `app/plan.md` is the procedure the builder followed and "
        "`app/module.py` the decision module it wrote. `runtime/` is the harness's fixed runtime, copied "
        "unchanged (`runtime/PIN`). Serve a version with `python -m runtime` from this folder.\n"
    )


async def _by_deadline(coros: list, wait_s: float, at_least: int = 3) -> list:
    """Results or errors in order; past wait_s, slow ones are dropped once at_least have answered."""
    tasks = [asyncio.ensure_future(c) for c in coros]
    done, pending = await asyncio.wait(tasks, timeout=wait_s)

    def answered():
        return sum(1 for t in done if t.exception() is None)

    while pending and answered() < at_least:
        more, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
        done |= more
    for t in pending:
        t.cancel()
    late = TimeoutError(f"still writing after {wait_s:.0f} s")
    return [(t.exception() or t.result()) if t in done else late for t in tasks]
