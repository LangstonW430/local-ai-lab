import { useEffect } from "react";

export function useEvery(ms: number, task: () => void): void {
  useEffect(() => {
    const timer = setInterval(task, ms);
    return () => clearInterval(timer);
  }, [ms]);
}
