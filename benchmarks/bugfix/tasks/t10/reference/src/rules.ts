export type Rule = (value: string) => string | null;

export const required: Rule = (value) => (value.trim().length > 0 ? null : "This field is required");

export const email: Rule = (value) => (value === "" || /^\S+@\S+\.\S+$/.test(value.trim()) ? null : "Enter a valid email");

export const maxLength =
  (limit: number): Rule =>
  (value) =>
    value.length <= limit ? null : `Use at most ${limit} characters`;
