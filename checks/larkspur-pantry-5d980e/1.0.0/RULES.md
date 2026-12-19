# larkspur-pantry-5d980e 1.0.0: which checks cover each rule

| Rule | Text | Assumed | Checks |
|---|---|---|---|
| R1 | Customers may skip, pause or change their box up to 48 hours before delivery. |  | C1, C2 |
| R2 | Missing or damaged items must be refunded to the customer's card if reported within 7 days. |  | C3, C4 |
| R3 | The kitchen packs deliveries on Tuesday, Thursday and Saturday each week. |  | C5, C6 |
| R4 | All customer tickets must be sorted on the same day they are received. |  | C7, C9 |
| R5 | If a customer files a second ticket about the same box, merge it with the first and act only once. |  | C7, C8, C9 |
| R6 | Replies must be signed 'The Larkspur Pantry team' and kept short and warm. |  | C7, C8, C9 |
| R7 | Every Monday at 09:00 Irish time the system files last week's packing report with kitchen_file_packing_report. |  | **none** |
| R8 | Refunds for missing items are issued to the card at the meal's price. |  | C3, C4 |
| R9 | Spoiled items receive store credit only with a photo; without a photo request one and do not move money. |  | **none** |
| R10 | Refunds of €300.00 or more require approval from Aoife in #accounts before payment. |  | **none** |
| R11 | Meals containing allergens listed in a customer's account must never be packed for that customer. |  | C14 |
