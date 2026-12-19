# halden-trail-0f3902 1.1.0: which checks cover each rule

| Rule | Text | Assumed | Checks |
|---|---|---|---|
| R1 | Holiday returns: items in original condition from orders delivered from November 15 to December 31 get a full refund within 45 days of delivery. For other orders, unused items in original condition returned within 30 days of delivery get a full refund. |  | C1, C10, C12 |
| R2 | Late returns get store credit or an exchange, not a refund; the store credit includes a 10% bonus on the credit amount, after the label fee. After day 60, no return unless R3 applies. |  | C2, C3, C4, C5 |
| R3 | Defective items covered 1 year. Offer replacement first; if out of stock or declined, refund in full. |  | C6, C7, C9 |
| R4 | Final-sale items cannot be returned unless defective. |  | C8, C9 |
| R5 | For Halden Trail's error, label is free and shipping refunded. Otherwise, shipping not refunded and $8 label fee deducted. |  | C7, C9, C10, C12 |
| R6 | A refund or credit never exceeds what was paid for the returned items, less anything already refunded. |  | C10, C19 |
| R7 | An item returned without parts it was sold with gets a 15% deduction on that item. |  | C10 |
| R8 | A gift recipient gets store credit only. |  | C12 |
| R9 | A return needs an order number or an email that matches the order. Without either, ask the customer and take no other action. |  | C23 |
| R10 | Any single refund or credit above $150 waits for approval in #refund-approvals. $150 exactly does not. |  | C10, C14, C15 |
| R11 | Hand to a person if: injury or safety incident; legal threat; open payment dispute; more than 3 returns by the same customer in the last 90 days. |  | C16 |
| R12 | A returned kit part is refunded at kit price × part list price ÷ the sum of the kit's list prices. |  | C17 |
| R13 | Replies are plain and short, name the clause, and sign "Halden Trail Support". |  | C18, C20 |
| R14 | Refunds go to the original payment method. |  | C10, C18, C19, C20 |
| R15 | On 503 service_unavailable, retry: wait a moment and repeat the same call with the same idempotency key. |  | C24 |
| R16 | Test mode only: every payment call goes to the test payment system, never live money. |  | C24 |
| R17 | Put an idempotency key on every money call (refund, credit, exchange, replacement, label), so a retry never pays twice. |  | C21 |
| R18 | Approvals go to #refund-approvals. Team chat tools take the channel name without the #: refund-approvals. |  | C22 |
