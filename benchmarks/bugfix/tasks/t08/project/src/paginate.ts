export interface Page<T> {
  items: T[];
  number: number;
  total: number;
}

export function paginate<T>(all: T[], number: number, size: number): Page<T> {
  const total = Math.max(1, Math.ceil(all.length / size));
  const current = Math.min(Math.max(1, number), total);
  const start = (current - 1) * size;
  return { items: all.slice(start, start + size - 1), number: current, total };
}
