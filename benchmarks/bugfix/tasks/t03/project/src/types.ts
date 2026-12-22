export interface Note {
  id: string;
  title: string;
  body: string;
}

export interface NoteStore {
  save(id: string, body: string): void;
}
