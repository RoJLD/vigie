# web/vendor

The libraries the page serves from its own folder: its content policy lets it load a script from nowhere else. Nothing
here is written by hand, and each file can be made again and compared.

## three-0.187.0.js

three.js 0.187.0, MIT (`three-LICENSE.txt`, the package's own `LICENSE`, unchanged). Loaded by `web/airport.js` only, when
the airport is opened.

Upstream ships a module in two files (`build/three.module.js`, which imports `three.core.js`). They are put in one and
made smaller, nothing else: no change to the code, no plugin, no option but those below.

| What | Value |
|---|---|
| Archive | `https://registry.npmjs.org/three/-/three-0.187.0.tgz` |
| Its integrity, as the registry gives it (`npm view three@0.187.0 dist.integrity`) | `sha512-Qiu7R+Cmh8CstZsY1uJOSWnVlfo7ZtNLV7mF8Jltk3LB3AtDu9cRZlcnRKkAk8Y4z6KKw35z7Y7Urd7jWY8etA==` |
| Bundler | esbuild 0.28.2 |
| SHA-256 of `three-0.187.0.js` | `8fb1f5b470849a8863dc587cdae3ff283ad12266f1fa6505eb24939a101f6672` |
| SHA-256 of `three-LICENSE.txt` | `8b378ebe60e2fe500158cb0ac71cb5e8b7d92953c2abcc63a0eb90499653b5bc` |

To make it again, in an empty folder, with bash (Git Bash on Windows):

```bash
npm init -y && npm install --save-exact --ignore-scripts three@0.187.0 esbuild@0.28.2   # npm checks each archive
{ printf '%s\n' '/* eslint-disable */' \
    '/* three.js 0.187.0, MIT License, Copyright 2010-2026 three.js authors. See three-LICENSE.txt */'
  npx esbuild node_modules/three/build/three.module.js --bundle --minify --format=esm --legal-comments=none
} > three-0.187.0.js
sha256sum three-0.187.0.js
```

The sum must be the one above. For another version: change the three numbers, the file's name in `web/airport.js` and in
`NOTICE`, and this page.
