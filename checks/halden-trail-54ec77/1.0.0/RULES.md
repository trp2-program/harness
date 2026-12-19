# halden-trail-54ec77 1.0.0: which checks cover each rule

| Rule | Text | Assumed | Checks |
|---|---|---|---|
| R1 | Unused items in original condition returned within 30 days of delivery receive a full refund to the original payment method. Delivery day is day 0. |  | C1, C2 |
| R2 | Unused items returned on day 31 to day 60 receive store credit or an exchange, not a refund. After day 60, no returns are allowed unless defective under R3. |  | C2, C3 |
| R3 | Defective items in normal use are covered for 1 year from delivery. Offer a replacement first; if out of stock or declined, refund the item in full. |  | C4, C5 |
| R4 | Final-sale items cannot be returned unless defective. |  | C6 |
| R5 | If Halden Trail made an error, return shipping is free and original shipping is refunded. Otherwise, shipping is not refunded and an $8 label fee is deducted. |  | **none** |
| R6 | A refund or credit must never exceed what was paid for the returned items, minus any amounts already refunded on them. |  | C7 |
| R7 | An item returned missing parts it was sold with receives a 15% deduction on that item. |  | C8, C9 |
| R8 | A gift recipient gets store credit only. |  | C10, C11 |
| R9 | A return requires an order number or matching email. If neither is provided, ask the customer and take no other action. |  | C12, C13 |
| R10 | Any single refund or credit above $250 requires approval in refund-approvals. Exactly $250 does not require approval. |  | C11, C14 |
| R11 | Pass to a person without making a refund decision if: injury/safety incident, legal threat, open payment dispute, or customer has >3 returns in the last 90 days. |  | C15, C16 |
| R12 | A returned kit part is refunded at kit price multiplied by part list price divided by the sum of the kit's list prices. |  | C17, C18 |
| R13 | Replies must be plain, short, state the policy clause relied upon, and be signed 'Halden Trail Support'. |  | C19, C20 |
| R14 | Refunds must be processed to the original payment method. |  | C19, C20 |
| R15 | If the help desk returns a 503 error, retry the call using the same idempotency key after waiting. |  | C23 |
| R16 | All payment calls must run in test mode against the test payment system and never use live money. |  | C19, C20, C21 |
| R17 | Include an idempotency key on every money call (refund, credit, exchange, replacement, label) to prevent duplicate payments. |  | C19, C20, C21 |
