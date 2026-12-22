import { ExerciseRow } from "./ExerciseRow.js";
import type { Workout } from "./types.js";
import { totalVolume } from "./volume.js";

export function WorkoutCard({ workout }: { workout: Workout }) {
  const volume = totalVolume(workout);
  return (
    <section>
      <h2>{workout.date}</h2>
      <ul>
        {workout.exercises.map((exercise) => (
          <ExerciseRow key={exercise.name} exercise={exercise} />
        ))}
      </ul>
      <p>{volume > 0 ? `Total lifted: ${volume} kg` : "Bodyweight session"}</p>
    </section>
  );
}
