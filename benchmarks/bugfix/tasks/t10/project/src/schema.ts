import { email, maxLength, required, type Rule } from "./rules.js";
import type { Application, Errors } from "./types.js";

export const fields: { name: keyof Application; label: string; rules: Rule[] }[] = [
  { name: "fullName", label: "Full name", rules: [required, maxLength(80)] },
  { name: "email", label: "Email", rules: [required, email] },
  { name: "emergencyContact", label: "Emergency contact", rules: [required] },
  { name: "notes", label: "Notes (optional)", rules: [maxLength(200)] },
];

export function validate(application: Application): Errors {
  const errors: Errors = {};
  for (const { name, rules } of fields) {
    const message = rules.map((rule) => rule(application[name])).find((m) => m !== null);
    if (message) errors[name] = message;
  }
  return errors;
}
