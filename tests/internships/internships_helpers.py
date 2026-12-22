"""Invented postings and labels. Nothing here comes from a real job board."""

from lab.tasks.internships import store


def add(number: int, body: str = "") -> str:
    pid = store.posting_id("greenhouse", "examplecorp", str(number))
    text = (f"Title: Software Intern {number}\nCompany: examplecorp\nLocation: Nowhere\n\n"
            f"{body or f'This is the invented posting number {number}.'}\n")
    store.add_posting({"id": pid, "source": "greenhouse", "company": "examplecorp",
                       "job_id": str(number), "title": f"Software Intern {number}", "url": ""}, text)
    return pid


def label(fit: str = "strong", eligible: str = "yes", deadline: str = "not stated") -> dict:
    return {"eligible": eligible, "deadline": deadline, "fit": fit, "reason": "invented"}


def labeled_set(count: int) -> list[str]:
    labels = store.Labels(store.data_root() / "labels.json")
    ids = []
    for n in range(count):
        pid = add(n)
        fit = ("strong", "maybe", "no", "no", "no")[n % 5]
        labels.save(pid, label(fit, "no" if fit == "no" else "yes"))
        ids.append(pid)
    return ids
