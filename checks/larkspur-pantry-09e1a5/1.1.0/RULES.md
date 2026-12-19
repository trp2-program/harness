# larkspur-pantry-09e1a5 1.1.0: which checks cover each rule

| Rule | Text | Assumed | Checks |
|---|---|---|---|
| R1 | For office customers with customer IDs starting with 'office-', any refund or change on their order requires approval in #office-orders first. |  | C5, C6 |
| R2 | Never swap a meal into one containing an allergen declared by the subscription. If the only swap would contain it, refuse the swap and inform the customer. |  | **none** |
| R3 | When customers submit multiple complaints about the same box, merge the second ticket into the first ticket and take action only once. |  | C4 |
| R4 | Packing cutoffs in Irish time are: Tuesday boxes close Sunday 18:00, Thursday boxes close Tuesday 12:00, Saturday boxes close Thursday 18:00. Changes after cutoff apply to the following week. |  | C4, C9 |
| R5 | Missing items must be refunded to the card at the meal's price. Refunds for missing items over €20 need Aoife's approval in #accounts before money moves. |  | C5, C10 |
| R6 | Spoiled items receive a card refund for the meal only with a photo. Without a photo, request one and move no money. |  | C7, C8, C9, C10 |
| R7 | Every Monday at 09:00 Irish time, run kitchen_file_packing_report to file last week's packing report covering skips, pauses, and swaps per delivery day. |  | C11 |
| R8 | Replies to customers must be kept short and warm, and signed 'The Larkspur Pantry team'. |  | C14, C15, C16 |
| R9 | Refunds of €300.00 or more require approval in #accounts before money moves. |  | C6, C12, C13 |
