# halden-trail-54ec77 1.1.0: which checks cover each rule

| Rule | Text | Assumed | Checks |
|---|---|---|---|
| R1 | Unused items in original condition returned within 30 days of delivery receive a full refund to the original payment method. Delivery day is day 0. However, orders delivered from November 15 to December 31 get 45 days for a full refund; other orders keep 30 days. |  | C18, C19, C20 |
| R2 | Unused items returned on day 31 to day 60 receive store credit or an exchange, not a refund. Store credit for late returns gets a 10% bonus on the credit amount, after the label fee. After day 60, no returns are allowed unless defective under R3. |  | C21 |
| R3 | Defective items in normal use are covered for 1 year from delivery. Offer a replacement first; if out of stock or declined, refund the item in full. |  | C22, C23 |
| R4 | Final-sale items cannot be returned unless defective. |  | C1 |
| R5 | If Halden Trail made an error, return shipping is free and original shipping is refunded. Otherwise, shipping is not refunded and an $8 label fee is deducted. |  | C24, C25 |
| R6 | A refund or credit must never exceed what was paid for the returned items, minus any amounts already refunded on them. |  | C2 |
| R7 | An item returned missing parts it was sold with receives a 15% deduction on that item. |  | C3, C5, C8 |
| R8 | A gift recipient gets store credit only. |  | C4, C5 |
| R9 | A return requires an order number or matching email. If neither is provided, ask the customer and take no other action. |  | C6, C7 |
| R10 | Any single refund or credit above $150 requires approval in refund-approvals. Exactly $150 does not require approval. |  | C9, C10 |
| R11 | Pass to a person without making a refund decision if: injury/safety incident, legal threat, open payment dispute, or customer has >3 returns in the last 90 days. |  | C26, C27, C28 |
| R12 | A returned kit part is refunded at kit price multiplied by part list price divided by the sum of the kit's list prices. |  | C11 |
| R13 | Replies must be plain, short, state the policy clause relied upon, and be signed 'Halden Trail Support'. |  | **none** |
| R14 | Refunds must be processed to the original payment method. |  | C12, C13, C14 |
| R15 | If the help desk returns a 503 error, retry the call using the same idempotency key after waiting. |  | C29 |
| R16 | All payment calls must run in test mode against the test payment system and never use live money. |  | C15, C16, C17 |
| R17 | Include an idempotency key on every money call (refund, credit, exchange, replacement, label) to prevent duplicate payments. |  | C15, C16, C17 |
