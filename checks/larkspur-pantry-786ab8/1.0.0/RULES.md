# larkspur-pantry-786ab8 1.0.0: which checks cover each rule

| Rule | Text | Assumed | Checks |
|---|---|---|---|
| R5 | Deliveries are made only on Tuesday, Thursday and Saturday. |  | C5 |
| R31-1 | Tuesday box cutoff is Sunday 18:00 Irish time. |  | C1, C2 |
| R31-2 | Thursday box cutoff is Tuesday 18:00 Irish time. |  | **none** |
| R31-3 | Saturday box cutoff is Thursday 18:00 Irish time. |  | C6, C7 |
| R31-4 | Changes after a day’s cutoff apply to the following week. |  | C2, C7, C8, C10 |
| R32 | Never swap a meal into a box that contains an allergen declared for that subscription. |  | C3, C4, C9, C10 |
| R33 | If a customer creates a second ticket about the same box, merge it into the first ticket and act only once. |  | C11, C12 |
| R43 | Every Monday at 09:00 Irish time generate and file last week’s packing report named kitchen_file_packing_report. |  | C13, C14 |
| R13 | Missing items are refunded to the card at the meal price; spoiled items receive store credit only with a photo, otherwise request a photo and do not move money. |  | C15, C16, C17, C18 |
| R16 | Refunds of €300.00 or more require Aoife’s approval in the #accounts channel before money is moved. |  | **none** |
| R29 | Any refund or change on an office order (customer id starting with "office-") must be approved by Tomás in #office-orders before processing. |  | **none** |
| R52 | Customer replies must be short, warm, signed 'The Larkspur Pantry team', and reference the relevant policy rule. |  | **none** |
