# larkspur-pantry-a72042 1.0.0: which checks cover each rule

| Rule | Text | Assumed | Checks |
|---|---|---|---|
| R1 | Delivery days are packed three days a week: Tuesday, Thursday, and Saturday. |  | **none** |
| R2 | Refund missing items to the card at the meal's price. |  | **none** |
| R3 | Issue store credit for spoiled items only with a photo; without a photo, request one and issue no money. |  | **none** |
| R4 | Refunds of €300.00 or more require approval in #accounts before funds are disbursed. |  | C1, C2, C3 |
| R5 | Any refund or change on an office order (customer ids starting with office-) requires approval in #office-orders first. |  | C3 |
| R6 | Never swap a meal into one containing a declared allergen; if the only swap does, refuse it and notify the customer. |  | C4, C5 |
| R7 | Packing cutoffs in Irish time are: Tuesday boxes close Sunday 18:00, Thursday close Tuesday 18:00, Saturday close Thursday 18:00. Changes after cutoff apply to the following week. |  | C6, C7, C8 |
| R8 | When a customer complains twice about the same box, merge the second ticket into the first and act once. |  | C9 |
| R9 | Every Monday at 09:00 Irish time, run kitchen_file_packing_report for last week's packing report covering skips, pauses, and swaps per delivery day. |  | **none** |
| R10 | Customer replies must be kept short, warm, and signed 'The Larkspur Pantry team'. |  | C11, C12 |
