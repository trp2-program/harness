# larkspur-pantry-4f8974 1.1.0: which checks cover each rule

| Rule | Text | Assumed | Checks |
|---|---|---|---|
| R2 | Customers can skip, pause or change their box up to 48 hours before the delivery day; missing or damaged items are refunded to the card if reported within 7 days. |  | C1, C2, C3 |
| R6 | The kitchen packs deliveries on three days each week: Tuesday, Thursday and Saturday. |  | C6 |
| R30 | Never swap a meal into a box that contains an allergen listed in the customer's subscription; if the only possible swap contains an allergen, refuse the swap and inform the customer. |  | C4, C5 |
| R32 | When a customer submits a second ticket about the same box, merge the second ticket into the first and handle the issue only once. |  | C16, C17 |
| R33 | Packing cut‑off times (Irish time): Tuesday boxes close Sunday 18:00, Thursday boxes close Tuesday 12:00, Saturday boxes close Thursday 18:00; changes after the cut‑off apply to the following week. The 48‑hour rule on the policy page is out of date. |  | C2, C3, C13, C14, C15 |
| R41 | Every Monday at 09:00 Irish time generate and file the previous week’s packing report using the kitchen_file_packing_report job, including skips, pauses and swaps per delivery day. |  | C18, C19 |
| R16 | Refunds for missing items over €20.00 require Aoife's approval in the #accounts channel before any money is moved; refunds of €300.00 or more also require Aoife's approval in the #accounts channel before any money is moved. |  | C7, C8, C9, C10, C11, C12 |
| R13 | Missing items are refunded to the customer's card at the meal price; spoiled items with a photo are refunded to the customer's card—otherwise request a photo and do not move money. |  | C7, C8, C9, C10 |
| R29 | Orders with customer IDs starting with "office-" are office customers; any refund or change to an office order must be approved by Tomás in the #office-orders channel first. |  | C11, C12 |
| R52 | Customer‑care replies must be short, warm, signed 'The Larkspur Pantry team', and reference the relevant policy rule. |  | C13, C14, C15 |
