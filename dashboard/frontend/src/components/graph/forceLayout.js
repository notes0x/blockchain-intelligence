import * as d3 from "d3";

// BFS hop-depth from the seed; tags node._hop (0 = seed). Used by forceRadial.
export function hopDepth(nodes, links, seedId) {
  const adj = new Map(nodes.map((n) => [n.id, []]));
  links.forEach((l) => {
    const s = typeof l.source === "string" ? l.source : l.source.id;
    const t = typeof l.target === "string" ? l.target : l.target.id;
    adj.get(s)?.push(t);
    adj.get(t)?.push(s);
  });
  nodes.forEach((n) => { n._hop = Infinity; });
  const seed = nodes.find((n) => n.id === seedId);
  if (seed) seed._hop = 0;
  const queue = seed ? [seed.id] : [];
  while (queue.length) {
    const id = queue.shift();
    const d = nodes.find((n) => n.id === id)._hop;
    (adj.get(id) || []).forEach((nb) => {
      const node = nodes.find((n) => n.id === nb);
      if (node && node._hop > d + 1) { node._hop = d + 1; queue.push(nb); }
    });
  }
  nodes.forEach((n) => { if (!isFinite(n._hop)) n._hop = 1; });
}

const RING = 190; // px between hop rings

// forceRadial pulls a node to its hop ring — but ONLY new, unsaved nodes.
// A node is exempt if it has a saved position (n._saved === true) or is pinned.
export function buildSimulation({ nodes, links, width, height, seedId, rScale }) {
  hopDepth(nodes, links, seedId);
  const cx = width / 2, cy = height / 2;

  return d3.forceSimulation(nodes)
    .force("link", d3.forceLink(links).id((d) => d.id)
      .distance((l) => 120 + 60 * Math.abs((l.source._hop ?? 1) - (l.target._hop ?? 1)))
      .strength(0.6))
    .force("charge", d3.forceManyBody().strength(-340))
    .force("collision", d3.forceCollide().radius((d) => rScale(d.totalEth) + 16).iterations(2))
    .force("x", d3.forceX(cx).strength(0.02))
    .force("y", d3.forceY(cy).strength(0.02))
    .force("radial", d3.forceRadial(
      (d) => d._hop * RING, cx, cy,
    ).strength((d) => (d._saved || d._pinned || d.id === seedId) ? 0 : 0.55));
}
