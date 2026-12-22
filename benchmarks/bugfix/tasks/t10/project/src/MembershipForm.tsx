import { useState, type FormEvent } from "react";
import { fields, validate } from "./schema.js";
import type { Application, Errors } from "./types.js";

const blank: Application = { fullName: "", email: "", emergencyContact: "", notes: "" };

export function MembershipForm({ onJoin }: { onJoin: (application: Application) => void }) {
  const [values, setValues] = useState(blank);
  const [errors, setErrors] = useState<Errors>({});
  const [done, setDone] = useState(false);

  function submit(event: FormEvent) {
    event.preventDefault();
    const found = validate(values);
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    onJoin(values);
    setDone(true);
  }

  if (done) return <p>Welcome to the climbing club!</p>;

  return (
    <form onSubmit={submit} noValidate>
      {fields.map(({ name, label }) => (
        <div key={name}>
          <label>
            {label}
            <input value={values[name]} onChange={(e) => setValues({ ...values, [name]: e.target.value })} />
          </label>
          {errors[name] && <p role="alert">{errors[name]}</p>}
        </div>
      ))}
      <button>Join</button>
    </form>
  );
}
