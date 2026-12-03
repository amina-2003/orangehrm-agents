# PIM Add Employee

> Team notes written from general knowledge of OrangeHRM 5. Verify every label and
> message against your own instance and the official documentation, then enrich this file.

## Purpose
The Add Employee page (URL path `/pim/addEmployee`) creates a new employee record. It is
reachable from the PIM menu (Add Employee tab) or from the "+ Add" button on the Employee List.

## Fields
- Employee Full Name: First Name, Middle Name, Last Name (three text fields)
- Employee Id (text field, pre-filled with a generated value)
- Profile photo upload (optional)
- Create Login Details (toggle switch)

When "Create Login Details" is switched on, more fields appear: Username, Status (Enabled or
Disabled), Password and Confirm Password.

## Required fields and validation
- First Name and Last Name are required. Leaving them empty shows the message "Required" under
  the field and prevents saving.
- Middle Name is optional.
- Employee Id must be unique. Reusing an existing id shows an error such as "Employee Id already exists".
- Name fields have a maximum length (about 30 characters); longer values show a "Should not exceed
  30 characters" message.
- Login details have their own rules (minimum username length, password strength, matching
  confirmation password).

## Buttons
Cancel (leaves the page without saving) and Save (submits the form).

## Result of a successful save
- A success notification appears (typically "Successfully Saved").
- The application redirects to the Personal Details page of the new employee
  (URL path like `/pim/viewPersonalDetails/empNumber/<number>`), where the full name is displayed.
- The new employee is then findable from the Employee List.

## Pitfalls for automated tests
- Use unique fictitious names (for example a prefix plus a timestamp) so tests can be rerun
  without collisions and so test data is easy to identify.
- The success notification is temporary: assert it promptly or assert the redirect and the name instead.
- Wait for the form to finish loading before filling it.
