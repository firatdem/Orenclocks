// The sign-in dial follows the device. The crew dial uses server time in the
// configured organization zone. Neither dial supplies timestamps to the API.
function shape(name, attributes) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [key, val] of Object.entries(attributes)) node.setAttribute(key, val);
  return node;
}

export function dial(svg) {
  const clock = shape("circle", {r: 97, fill: "var(--face)", stroke: "var(--ink)", "stroke-width": 4});
  svg.replaceChildren(clock);
  for (let n = 0; n < 60; n++) {
    const hour = n % 5 === 0;
    svg.append(shape("path", {
      d: hour ? "M0 -88v14" : "M0 -88v5", transform: "rotate(" + n * 6 + ")",
      stroke: "var(--ink)", "stroke-width": hour ? 4 : 1.1, class: hour ? "hour-mark" : "minute-mark"
    }));
  }
  function hand(length, width, color, tail = 0) {
    const line = shape("path", {d: "M0 " + tail + "V-" + length, stroke: color, "stroke-width": width});
    svg.append(line);
    return angle => line.setAttribute("transform", "rotate(" + angle + ")");
  }
  const hours = hand(49, 9, "var(--ink)", 5);
  const minutes = hand(71, 6, "var(--ink)", 6);
  const seconds = hand(80, 2, "var(--vermilion)", 19);
  svg.lastChild.classList.add("second-hand");
  svg.append(shape("circle", {r: 5.5, fill: "var(--vermilion)"}));
  let zone, format;
  return (instant, timezone) => {
    if (!format || timezone !== zone) {
      zone = timezone;
      format = new Intl.DateTimeFormat("en-GB", {timeZone: zone, hourCycle: "h23",
        hour: "2-digit", minute: "2-digit", second: "2-digit"});
    }
    const [h, m, s] = format.format(instant).split(":").map(Number);
    hours(h * 30 + m / 2);
    minutes(m * 6 + s / 10);
    seconds(s * 6);
  };
}
