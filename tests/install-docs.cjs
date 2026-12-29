// Check both the tagged checkout and the public instructions without network access.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.join(__dirname, "..");
const read = file => fs.readFileSync(path.join(root, file), "utf8").replaceAll("\r\n", "\n");
const readme = read("README.md");
const guide = read("docs/deployment.md");
const agents = read("AGENTS.md");
const prompt = doc => doc.split("```text\n")[1].split("\n```")[0];

test("preflight accounts for stopped projects and persistent data", () => {
  for (const doc of [readme, guide, agents]) assert.match(doc, /docker compose ls --all/);
  for (const doc of [guide, agents]) assert.match(doc, /docker volume ls/);
  assert.match(guide, /\.HostConfig\.PortBindings/);
});

test("manual and agent instructions verify the same candidate before setup", () => {
  const message = prompt(readme);
  assert.equal(message, prompt(read("docs/operator-prompt.md")));
  const tag = read("CHANGELOG.md").match(/^## (v\S+)/m)[1];
  assert.ok(message.includes(`Install tag ${tag} `));
  assert.ok(readme.includes(`git switch --detach ${tag}`));
  const file = `docs/revisions/${tag}.txt`;
  const url = `https://raw.githubusercontent.com/firatdem/Orenclocks/main/${file}`;
  // The tag can link to its own revision. Only the subsequent commit can embed it.
  let expected = url;
  if (fs.existsSync(path.join(root, file))) {
    expected = read(file).trim();
    assert.match(expected, /^[a-f0-9]{40}$/);
  }
  assert.ok(message.includes(expected));
  const crew = read("docs/operator-prompt.md").split("```text\n")[2].split("\n```")[0];
  assert.ok(crew.includes(`Use tag ${tag}`));
  assert.ok(crew.includes(expected));
  assert.match(crew, /approval before deployment/);
  assert.match(crew, /phone access/);
  for (const doc of [readme.split("## Install manually")[1], guide]) {
    assert.ok(doc.includes(`refs/tags/${tag}^{commit}`));
    assert.ok(doc.includes("git rev-parse HEAD"));
    assert.ok(doc.includes(expected));
  }
});

test("the same image bootstraps Postgres without a host SQL mount on both paths", () => {
  assert.match(read(".dockerignore"), /^!ops\/init\.sql$/m);
  assert.match(read("Dockerfile"), /COPY --chmod=0444 ops\/init\.sql \/docker-entrypoint-initdb\.d\/01-init\.sql/);
  for (const file of ["compose.yaml", "ops/compose.check.yaml"]) {
    assert.doesNotMatch(read(file), /ops\/init\.sql/);
    assert.match(read(file), /target: database/);
  }
});

test("agent handoff covers invitations and separate temporary passwords", () => {
  assert.match(readme, /^## Invite a team member$/m);
  assert.ok(agents.includes("README.md#invite-a-team-member"));
  for (const doc of [prompt(readme), agents, guide]) {
    assert.match(doc, /Copy invitation/);
    assert.match(doc, /temporary passwords? separate/i);
  }
});
