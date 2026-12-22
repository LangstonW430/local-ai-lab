export interface Exercise {
  name: string;
  sets: number;
  reps: number;
  addedKg: number;
}

export interface Workout {
  date: string;
  exercises: Exercise[];
}
