import type { Exercise, Workout } from "./types.js";

export function exerciseVolume(exercise: Exercise): number {
  return exercise.sets * exercise.reps * exercise.addedKg;
}

export function totalVolume(workout: Workout): number {
  return workout.exercises.reduce((sum, e) => sum + exerciseVolume(e), 0);
}
