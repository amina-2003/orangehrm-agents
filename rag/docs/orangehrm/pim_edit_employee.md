# PIM Edit Employee (Personal Details)

> Team notes written from general knowledge of OrangeHRM 5. Verify every label and
> message against your own instance and the official documentation, then enrich this file.

## Purpose
Opening an employee from the Employee List shows the Personal Details page
(URL path `/pim/viewPersonalDetails/empNumber/<number>`). It lets users modify the record.

## Content
- Employee Full Name: First Name, Middle Name, Last Name
- Employee Id, Other Id, Driver's License Number, License Expiry Date
- Nationality (dropdown), Marital Status (dropdown), Date of Birth (date field)
- Gender (radio buttons: Male, Female)
- Each block has its own Save button.

A side menu on the left links to other sections of the employee record: Contact Details,
Emergency Contacts, Dependents, Immigration, Job, Salary, Tax Exemptions, Report-to,
Qualifications, Memberships.

## Editing behavior
- Changing a field and clicking Save in the same block updates the record and shows a success
  notification (typically "Successfully Updated" on edit).
- First Name and Last Name remain required: clearing them shows "Required" and blocks saving.
- After saving, reloading the page should display the new values.

## Pitfalls for automated tests
- Several blocks each have a Save button: scope the locator to the block (by its heading or label).
- Date fields use a fixed format shown as a placeholder; fill them in that format.
- Verify persistence by reloading the page and checking the field value.
