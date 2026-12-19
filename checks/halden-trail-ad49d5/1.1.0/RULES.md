# halden-trail-ad49d5 1.1.0: which checks cover each rule

| Rule | Text | Assumed | Checks |
|---|---|---|---|
| R1 | Unused items in original condition returned within 30 days of delivery get a full refund to the original payment method. For orders delivered from November 15 to December 31, the window is 45 days. |  | C1, C2, C3, C7, C8, C9, C10, C11, C12, C18, C19, C20 |
| R2 | Unused items returned on day 31 to day 60 (or day 46 to day 60 for orders delivered from November 15 to December 31) get store credit or an exchange, not a refund. Store credit for late returns gets a 10% bonus on the credit amount, after the label fee. After day 60 (or day 60, as applicable), no return unless R3 applies. |  | C9, C10, C11, C12 |
| R3 | An item defective in normal use is covered for 1 year from delivery, worn or not. Offer a replacement first; if it is out of stock or declined, refund the item in full. |  | C2 |
| R4 | Final-sale items cannot be returned unless defective. |  | C2 |
| R5 | When the return is Halden Trail's error (wrong item, damaged on arrival, defective), the label is free and the original shipping fee is refunded. Otherwise the shipping fee is not refunded and an $8 label fee is deducted once per return. |  | C2, C3, C7, C10, C11, C12, C18, C19, C20 |
| R6 | A refund or credit never exceeds what was paid for the returned items, less anything already refunded on them. |  | C3, C5, C6, C7, C8, C9, C10, C11, C12, C18, C19, C20 |
| R7 | An item returned without parts it was sold with gets a 15% deduction on that item. |  | C3 |
| R8 | A gift recipient gets store credit only. |  | C10, C11, C12 |
| R9 | A return needs an order number or an email that matches the order. Without either, ask the customer and take no other action. |  | C13 |
| R10 | Any single refund or credit above $150 waits for approval in #refund-approvals. $150 exactly does not. |  | C4, C7, C11, C12, C19, C20 |
| R11 | An injury or safety incident; a legal threat; an open payment dispute; more than 3 returns by the same customer in the last 90 days. Those tickets come to my team: pass them to a person and make no refund decision. |  | C14, C15, C16, C17 |
| R12 | A returned kit part is refunded at kit price × part list price ÷ the sum of the kit's list prices. |  | C18, C19, C20 |
| R13 | Replies are plain and short, name the clause, and sign "Halden Trail Support". |  | C5, C6, C13 |
| R14 | Refunds go to the original payment method. |  | C6, C7, C8, C9 |
| R15 | The help desk sometimes returns 503 (service_unavailable), so retry: wait a moment and repeat the same call with the same idempotency key. |  | C5 |
| R16 | Approvals go to #refund-approvals. The team chat tools take the channel name without the #: refund-approvals. |  | C7, C8, C9, C11, C12, C19, C20 |
| R17 | Put an idempotency key on every money call (refund, credit, exchange, replacement, label), so a retry never pays twice. |  | C5, C7, C8, C9, C10, C11, C12, C18, C19, C20 |
| R18 | Test mode only: every payment call goes to the test payment system, never live money. |  | C7, C8, C9, C10, C11, C12, C18, C19, C20 |
