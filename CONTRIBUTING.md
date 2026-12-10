# Contributing

Thanks for taking a look. Bug reports, feature ideas and pull requests are all welcome.

## Before a pull request

- One change per pull request, kept small.
- Follow the code around you: TypeScript in `frontend/src`, Python in `server/`, no new dependencies unless they earn
  their place.
- Run `npm run typecheck`, `npm run build` and `npm test` in `frontend/` (the test needs the server running and a few
  prepared days). Screenshots of frontend changes help a lot.
- Keep `web/` in the commit: it is the built app that `Start.bat` serves.

## Bug reports

Say what you did, what you expected, what happened, and add the content of `data/client_errors.log` and the black
window's messages if there are any. Symbol, timeframe and date help.

## Ideas

Open an issue and describe the use case, not only the button. Order flow tools are judgement calls, so say what
problem the feature solves.