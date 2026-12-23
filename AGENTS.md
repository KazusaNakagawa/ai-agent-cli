# AGENTS.md

Instructions for coding agents (Codex and others) working in this repository.

Read [CLAUDE.md](CLAUDE.md) first: it is the project guide for every agent, covering layout, commands, config files, code style and git conventions. The rule below is repeated here because breaking it takes down the user's running app.

## Building `apps/web` while a dev server runs

The user usually keeps `bin/serve.sh` running from this checkout: the API on port 8000 and `next dev` on port 3000, which uses `apps/web/.next`. A second Next.js process writing to the same `.next` overwrites the dev server's files, and every page then returns 500 (`Cannot find module './NNNN.js'`, `routes-manifest.json` ENOENT).

So while a dev server may be running:

- **Do not** run `npm run build`, `next build` or a second `next dev` with the default output directory, and do not run `bin/quality-gate.sh full` (its build stage writes to `.next`).
- **Build into its own directory**, then restore the two files `next build` rewrites to point at it:

  ```bash
  cd apps/web && NEXT_DIST_DIR=.next-build npm run build
  git restore apps/web/next-env.d.ts apps/web/tsconfig.json
  ```

  `.next-*/` is gitignored, so the output leaves no untracked files.
- **For a second dev server**, pass `NEXT_DIST_DIR=.next-<name>` too, and restore the same two files afterwards.
- **For the e2e suite**, use `cd apps/web && npm run test:e2e:isolated`, which runs in an isolated copy on other ports.
