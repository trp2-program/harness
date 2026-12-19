# halden-trail-b256ec 1.0.0: which checks cover each rule

| Rule | Text | Assumed | Checks |
|---|---|---|---|
| R1 | Unused items in original condition returned within 30 days of delivery get a full refund to the original payment method. |  | C1, C2, C4 |
| R2 | Late returns on day 31 to day 60 get store credit or exchange, not refund; after day 60, no return unless R3 applies. |  | **none** |
| R3 | An item defective in normal use is covered for 1 year from delivery, worn or not; offer replacement first, refund if out of stock or declined. |  | C7 |
| R4 | Final-sale items cannot be returned unless defective. |  | **none** |
| R5 | When return is Halden Trail's error, label is free and original shipping fee is refunded; otherwise shipping fee not refunded and $8 label fee deducted once. |  | C1, C2, C4 |
| R6 | A refund or credit never exceeds what was paid for the returned items, less anything already refunded on them. |  | C1, C2, C4 |
| R7 | An item returned without parts it was sold with gets a 15% deduction on that item. |  | C1 |
| R8 | A gift recipient gets store credit only. |  | C4 |
| R9 | A return needs an order number or matching email; without either, ask the customer and take no other action. |  | C3 |
| R10 | Any single refund or credit above $250 waits for approval in #refund-approvals; $250 exactly does not. |  | **none** |
| R11 | Hand to a person: injury/safety incident; legal threat; open payment dispute; more than 3 returns by same customer in last 90 days; no refund decision. |  | C5, C6, C8, C9, C10 |
| R12 | A returned kit part is refunded at kit price × part list price ÷ the sum of the kit's list prices. |  | C2, C7, C10 |
| R13 | Replies are plain and short, name the clause, and sign "Halden Trail Support". |  | **none** |
| R14 | On help desk 503 service_unavailable, retry: wait a moment and repeat same call with same idempotency key. |  | **none** |
| R15 | Test mode only: every payment call goes to test payment system, never live money. |  | **none** |
