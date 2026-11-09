<!-- In one or two plain sentences: what this pull request changes, and why. -->


## Checklist

- [ ] The title is `[TAG] : Description (HMDL-N)` and the branch is `feature/HMDL-N-...` or `fix/HMDL-N-...`, with the ticket's key.
- [ ] Tests for the new behavior were written first, seen failing, and now pass.
- [ ] The secret check passes locally: `bash scripts/check-no-secrets.sh --tree` exits 0.
- [ ] No credentials, no `.env`, and no `secrets.h` in the diff.
- [ ] Every new function and class has a comment saying what it does and why.
- [ ] Every line is one I can explain at the checkoff.
- [ ] No em dashes, and nothing the language rule in `CONTRIBUTING.md` rules out.
- [ ] The commits are my own, each one line as `[TAG] : Description` in the imperative, with no AI attribution or co-author trailers.
