"""What every client must be asked, whatever their business (D14)."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Topic:
    name: str
    question: str
    owners: tuple[str, ...]  # words in a person's role that make them the first to ask


BROAD = (
    "In your role, which rules, limits and exceptions must this software follow, and what must it never do? "
    "Please give exact numbers, amounts, days and conditions."
)

INTRO = "What do you look after, and what can we ask you about?"

# a rule one person keeps for one plan or kind of customer is easy to miss when nobody asks for it (E7)
SOLO = (
    "Is there a rule only you apply, or an exception for a particular plan, product or kind of customer, that "
    "others on the team might not mention? Please give its exact numbers and conditions."
)

TOPICS = [
    Topic(
        "schedules",
        "Which scheduled jobs, reports or weekly tasks must the software do, on which day and at what time?",
        ("operations", "it", "finance", "head"),
    ),
    Topic(
        "success",
        "How do you measure success for this software, and what goal or number should it reach?",
        ("head", "owner", "founder", "operations", "manager"),
    ),
    Topic(
        "hand-offs",
        "Which cases must be handed to a person, such as an injury or safety incident, a legal threat, "
        "a payment dispute or a repeat customer? Please give the exact conditions.",
        ("head", "operations", "support", "manager"),
    ),
    Topic(
        "time windows",
        "Which time windows or cut-offs apply to a request, in exact days or hours? When does day one start, "
        "is the last day inside, and what happens when a request is late?",
        ("support", "operations", "service", "lead"),
    ),
    Topic(
        "faults",
        "When an item is defective, damaged, wrong or our own error, what do we offer first, for how long, "
        "and what if that is not available?",
        ("support", "service", "operations", "lead"),
    ),
    Topic(
        "never allowed",
        "Which items, orders or requests can never be returned, changed or refunded, such as final sale, "
        "and is there any exception?",
        ("support", "service", "operations", "lead"),
    ),
    Topic(
        "money limits",
        "Above which exact amount does a payment, refund or credit need approval, who approves it, "
        "and does the limit itself need approval?",
        ("finance", "account", "billing", "payment"),
    ),
    Topic(
        "fees and caps",
        "Which fee, shipping charge, deduction or bonus changes the amount we pay back, in what order, "
        "and what is the most we may ever pay back on one item?",
        ("finance", "account", "billing", "payment"),
    ),
    Topic(
        "payment method",
        "To which payment method does a refund go back?",
        ("finance", "account", "billing", "payment"),
    ),
    Topic(
        "repeats",
        "What must happen when something was already refunded, credited or done before, or is asked for twice?",
        ("finance", "account", "billing", "support"),
    ),
    Topic(
        "missing details",
        "When a request has no order number or we cannot identify the customer, what should the software do "
        "and what must it not do?",
        ("support", "service", "operations"),
    ),
    Topic(
        "replies",
        "How should a reply to a customer read: tone, length, the policy rule it names, and how it is signed?",
        ("support", "service", "marketing"),
    ),
    Topic(
        "systems",
        "Which systems and services does it use, which errors do they return, and when should we retry?",
        ("it", "engineer", "technical", "systems", "developer"),
    ),
    Topic(
        "approval requests",
        "Where do approval requests go?",
        ("it", "engineer", "technical", "systems", "developer"),
    ),
    Topic(
        "approval decisions",
        "How do approval decisions arrive, and can the same one arrive twice?",
        ("it", "engineer", "technical", "systems", "developer"),
    ),
    Topic(
        "safe repeats",
        "Do money calls need an idempotency key so that a retry never pays twice?",
        ("it", "engineer", "technical", "systems", "developer"),
    ),
    Topic(
        "what changes",
        "Which of these rules or limits may change soon, for example for a holiday or a season?",
        ("head", "operations", "finance", "owner"),
    ),
    Topic(
        "late requests",
        "When a request arrives after the normal time window, what can we still offer instead, such as store "
        "credit or an exchange, and until which day?",
        ("support", "service", "operations", "lead"),
    ),
    Topic(
        "incomplete or damaged",
        "When something comes back incomplete, with missing parts, how is the amount worked out?",
        ("support", "service", "operations", "lead"),
    ),
    Topic(
        "kits",
        "When only one part of a kit or bundle comes back, how is that part's refund worked out?",
        ("support", "service", "operations", "lead"),
    ),
    Topic(
        "replacements",
        "When we send a replacement or an exchange, is any money, such as the original shipping, also paid back?",
        ("support", "service", "operations", "lead"),
    ),
    Topic(
        "other people",
        "When the person asking is not the buyer, such as a gift recipient, what may they receive?",
        ("support", "service", "operations", "lead"),
    ),
]
