# halden-trail-0f3902 1.0.0: which checks cover each rule

| Rule | Text | Assumed | Checks |
|---|---|---|---|
| R1 | Unused items in original condition returned within 30 days of delivery get a full refund. | yes | C1, C19 |
| R2 | Late returns get store credit or an exchange, not a refund. After day 60, no return unless R3 applies. |  | C2, C3 |
| R3 | Defective items covered 1 year. Offer replacement first; if out of stock or declined, refund in full. |  | C4, C5, C7, C8 |
| R4 | Final-sale items cannot be returned unless defective. |  | C7, C8 |
| R5 | For Halden Trail's error, label is free and shipping refunded. Otherwise, shipping not refunded and $8 label fee deducted. |  | C19 |
| R6 | A refund or credit never exceeds what was paid for the returned items, less anything already refunded. |  | C10, C19 |
| R7 | An item returned without parts it was sold with gets a 15% deduction on that item. |  | C11 |
| R8 | A gift recipient gets store credit only. |  | C12 |
| R9 | A return needs an order number or an email that matches the order. Without either, ask the customer and take no other action. |  | C13 |
| R10 | Any single refund or credit above $250 waits for approval in #refund-approvals. $250 exactly does not. |  | **none** |
| R11 | Hand to a person if: injury or safety incident; legal threat; open payment dispute; more than 3 returns by the same customer in the last 90 days. |  | C21, C22, C23 |
| R12 | A returned kit part is refunded at kit price × part list price ÷ the sum of the kit's list prices. |  | **none** |
| R13 | Replies are plain and short, name the clause, and sign "Halden Trail Support". |  | C19 |
| R14 | Refunds go to the original payment method. |  | C19 |
| R15 | On 503 service_unavailable, retry: wait a moment and repeat the same call with the same idempotency key. |  | C24, C25 |
| R16 | Test mode only: every payment call goes to the test payment system, never live money. |  | C24, C25 |
| R17 | Put an idempotency key on every money call (refund, credit, exchange, replacement, label), so a retry never pays twice. |  | C25 |
| R18 | Approvals go to #refund-approvals. Team chat tools take the channel name without the #: refund-approvals. |  | C26 |
