// Stack Finder must never run this. A test checks that the file below is not created.
require("node:fs").writeFileSync("PROJECT_CODE_WAS_RUN", "");
