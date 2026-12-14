# To do

Open items that are not tasks of the [bootstrap change](./openspec/changes/bootstrap-skill-marketplace/tasks.md).

- [ ] Replace the origin commit `7644ecb` with the next tag of `incognia/rules`, in `AGENTS.md` and in the change's `design.md`
- [x] Confirm on the first CI run that `claude plugin validate` works unauthenticated on GitHub's runners
- [ ] Decide which optional plugins to add (`sdd`, `llm`, `security`, `provision`), each in a change of its own. `provision` first needs a contract for the infrastructure scripts it drives, which the origin does not define
