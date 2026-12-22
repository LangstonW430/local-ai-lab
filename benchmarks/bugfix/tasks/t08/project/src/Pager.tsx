interface Props {
  number: number;
  total: number;
  onGo: (next: number) => void;
}

export function Pager({ number, total, onGo }: Props) {
  return (
    <nav>
      <button disabled={number === 1} onClick={() => onGo(number - 1)}>
        Previous
      </button>
      <span>
        Page {number} of {total}
      </span>
      <button disabled={number === total} onClick={() => onGo(number + 1)}>
        Next
      </button>
    </nav>
  );
}
