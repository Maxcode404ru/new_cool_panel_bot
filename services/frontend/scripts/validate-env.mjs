import { configurationProblems } from "./env-config.mjs";

const problems = configurationProblems(process.env);
if (problems.length) {
  for (const problem of problems) console.error(`CONFIGURATION ERROR: ${problem}`);
  process.exit(1);
}
