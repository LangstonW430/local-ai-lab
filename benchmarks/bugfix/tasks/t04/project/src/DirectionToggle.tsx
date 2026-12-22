import type { Direction } from "./types.js";

interface Props {
  value: Direction;
  onChange: (next: Direction) => void;
}

export function DirectionToggle({ value, onChange }: Props) {
  return (
    <div role="group" aria-label="Direction">
      {(["inbound", "outbound"] as const).map((option) => (
        <button key={option} aria-pressed={value === option} onClick={() => onChange(option)}>
          {option === "inbound" ? "To city" : "From city"}
        </button>
      ))}
    </div>
  );
}
