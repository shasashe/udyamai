"use strict";
// The real session guard from core.js, for tests that load only part of the app.
const fs = require("node:fs");
const path = require("node:path");

const core = fs.readFileSync(path.join(__dirname, "../frontend/js/core.js"), "utf8");
const from = core.indexOf("let sessionUserId = null;");
const to = core.indexOf("\nfunction setAuthState(", from);
if (from < 0 || to < 0) throw new Error("missing session guard in core.js");
module.exports = core.slice(from, to);
