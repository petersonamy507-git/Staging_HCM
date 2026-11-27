/** What may be typed in a box, decided by its name or label, so every search box and form of the app treats a person's name, a code or a phone number alike. */

/** Letters of any language, spaces, dots, apostrophes and hyphens: a person's name. */
export const onlyLetters = (text: string) => text.replace(/[^\p{L}\s.'’-]/gu, '')
export const onlyDigits = (text: string) => text.replace(/\D/g, '')
/** Digits and dashes: an employee code, a punch code, a CNIC. */
export const onlyCode = (text: string) => text.replace(/[^\d-]/g, '')
export const onlyPhone = (text: string) => text.replace(/[^\d+\s()./-]/g, '')

const norm = (text: string) => text.toLowerCase().replace(/[^a-z]/g, '')
const PERSON_NAMES = new Set(['employeename', 'firstname', 'lastname', 'fathername', 'fullname', 'middlename', 'mothername', 'spousename', 'nomineename', 'candidatename', 'applicantname', 'dependantname', 'emergencycontactperson', 'placeofbirth'])
const CODES = new Set(['employeecode', 'previousemployeecode', 'punchcode', 'cnic', 'cnicno', 'cniccode', 'emiratesid'])
const PHONES = new Set(['mobile', 'mobileno', 'mobilenumber', 'phone', 'phoneno', 'cell', 'cellno', 'relativemobileno', 'contactno', 'contactnumber'])
const DIGITS = new Set(['zipcode', 'postalcode', 'expectedconfirmationdays'])

/** The cleaner for a box called `name` (its key) or `label`, or undefined when anything may be typed. */
export function ruleFor(name: string, label = ''): ((text: string) => string) | undefined {
  for (const word of [norm(label), norm(name)]) {
    if (!word) continue
    if (PERSON_NAMES.has(word)) return onlyLetters
    if (CODES.has(word)) return onlyCode
    if (PHONES.has(word)) return onlyPhone
    if (DIGITS.has(word)) return onlyDigits
  }
  return undefined  // a plain key such as "name" is judged by its label only: "Project Name" may hold digits
}

/** `text` as the box named `name` (labelled `label`) lets it through. */
export const cleanInput = (name: string, label: string, text: string) => (ruleFor(name, label) ?? ((value: string) => value))(text)
