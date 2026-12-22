import type { Exercise } from "./types.js";

export function ExerciseRow({ exercise }: { exercise: Exercise }) {
  return (
    <li>
      <strong>{exercise.name}</strong> {exercise.sets} x {exercise.reps}
      {exercise.addedKg && <span> at {exercise.addedKg} kg</span>}
    </li>
  );
}
