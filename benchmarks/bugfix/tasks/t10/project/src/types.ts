export interface Application {
  fullName: string;
  email: string;
  emergencyContact: string;
  notes: string;
}

export type Errors = Partial<Record<keyof Application, string>>;
