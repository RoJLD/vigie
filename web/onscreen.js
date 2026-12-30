// Whether a scene is in the window's frame. A drawing loop asks it before each picture: a page may hold more than one
// scene, and what is scrolled away has nobody to draw for.

/**
 * @param {Element} stage what holds the scene
 * @param {() => void} back called each time it comes into the frame: what it shows may be old
 * @returns {{ seen: () => boolean, end: () => void }} `seen` is true until the browser has said otherwise, and always
 * in a browser that cannot say
 */
export function onScreen(stage, back) {
  let seen = true;
  if (typeof globalThis.IntersectionObserver !== "function") return { seen: () => true, end: () => undefined };
  const eye = new globalThis.IntersectionObserver((entries) => {
    // one call may carry several changes, the oldest first: the last is how things are now
    seen = entries.at(-1)?.isIntersecting ?? seen;
    if (seen) back();
  });
  eye.observe(stage);
  return { seen: () => seen, end: () => eye.disconnect() };
}
