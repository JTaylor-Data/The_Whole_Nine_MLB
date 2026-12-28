Dead files from frontend/js. Nothing here is loaded by any page.
- splits.js: page script with no page that loads it (no splits.html, no <script> tag anywhere). The /api/splits router is still live. To restore, git mv it back to frontend/js/ and add a page that loads it.
