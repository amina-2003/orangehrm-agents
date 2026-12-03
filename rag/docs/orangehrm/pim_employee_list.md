# PIM Employee List

> Team notes written from general knowledge of OrangeHRM 5. Verify every label and
> message against your own instance and the official documentation, then enrich this file.

## Purpose
The PIM (Personal Information Management) module manages employee records. The Employee List
page (URL path `/pim/viewEmployeeList`) shows all employees in a table and offers a search form.

## Search form
The Employee Information search form contains these filters:
- Employee Name (text field with autocomplete suggestions, placeholder "Type for hints...")
- Employee Id (text field)
- Employment Status (dropdown)
- Include (dropdown: Current Employees Only, Current and Past Employees, Past Employees Only)
- Supervisor Name (autocomplete text field)
- Job Title (dropdown)
- Sub Unit (dropdown)

Two buttons control the form: Reset (clears the filters) and Search (applies them).
The page also has a "+ Add" button that opens the Add Employee form.

## Search behavior
- Searching by an existing Employee Name or Employee Id returns matching rows in the table.
- The table header shows a record counter such as "(1) Record Found" or "(12) Records Found".
- A search without any match shows an information message "No Records Found".
- Reset clears the filters and shows the full list again.

## Results table
Columns: Id, First (& Middle) Name, Last Name, Job Title, Employment Status, Sub Unit, Supervisor,
Actions. Each row has action icons to edit or delete the employee. Clicking a row opens the
employee's Personal Details page.

## Pitfalls for automated tests
- The page loads data asynchronously: wait for the table or the record counter before asserting.
- Autocomplete fields need typing then selecting a suggestion; typing alone does not filter.
- Employee Id is the most reliable search key because it is unique.
