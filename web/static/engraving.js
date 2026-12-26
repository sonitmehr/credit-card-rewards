/*
 * Engraves a number into a card, the way banknotes hide a value in their line pattern:
 * fine parallel lines cross the card, then lift and thicken wherever the number is.
 *
 * <canvas class="engraving" data-text="5%"> fills its card. An element with data-engraving-box
 * in the same card marks where the number goes, and its --align puts the number on the left (0)
 * or right (1) of that space, so CSS decides the layout.
 */
class Engraving {
    static ANGLE = -0.3;   // slope of the lines, in radians
    static WIDTHS = ['expanded', 'normal', 'semi-condensed'];
    static font = width => `800 ${width} 200px "Anek Latin", sans-serif`;

    constructor(canvas) {
        this.canvas = canvas;
        this.ctx = canvas.getContext('2d');
        this.box = canvas.parentElement.querySelector('[data-engraving-box]');
        this.text = canvas.dataset.text || '';
        this.shown = 0;      // 0 = plain lines, 1 = number fully raised
        this.blend = 1;      // 0 = previous number, 1 = current number
        this.phase = 0;
        this.busy = false;
        this.still = matchMedia('(prefers-reduced-motion: reduce)').matches;
        document.fonts.load(Engraving.font('normal'), '5%₹').catch(() => {}).then(() => {
            this.ready = true;
            new ResizeObserver(() => this.resize()).observe(canvas);
        });
    }

    /** Changes the number. The lines settle into the new one. */
    show(text) {
        if (text === this.text) return;
        this.text = text;
        if (!this.number) return;
        this.previous = this.heights;
        this.number = this.trace(text);
        this.blend = this.still ? 1 : 0;
        this.raise();
        this.start();
    }

    /** While busy, the number sinks back and the lines flow across the card. */
    setBusy(busy) {
        this.busy = busy && !this.still;
        this.start();
    }

    resize() {
        const { clientWidth: w, clientHeight: h } = this.canvas;
        if (!w || !h) return;
        const ratio = Math.min(devicePixelRatio || 1, 2), style = getComputedStyle(this.canvas);
        Object.assign(this, { w, h, line: style.getPropertyValue('--engraving-line'), ink: style.getPropertyValue('--engraving-ink') });
        // Finer lines for smaller numbers, so they stay readable. Sharper screens can show finer lines.
        this.gap = Math.max(4.2 / Math.sqrt(ratio), Math.min(9, this.box.clientHeight / 34, this.box.clientWidth / 60));
        this.scale = Math.min(1, 3 / this.gap);  // the number is sampled from a smaller picture of itself
        this.canvas.width = w * ratio;
        this.canvas.height = h * ratio;
        this.ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
        this.number = this.trace(this.text);
        this.blend = 1;
        this.raise();
        if (this.still) this.shown = 1;
        this.draw();
        this.start();
    }

    /** Draws the number small, blurs it, and returns how raised each point of the card should be, from 0 to 1. */
    trace(text) {
        const s = this.scale, w = this.columns = Math.ceil(this.w * s) + 1, h = this.rows = Math.ceil(this.h * s) + 1;
        const canvas = document.createElement('canvas');
        canvas.width = w;
        canvas.height = h;
        const ctx = canvas.getContext('2d', { willReadFrequently: true });
        ctx.letterSpacing = '6px';  // keeps small digits from running together
        const card = this.canvas.getBoundingClientRect(), box = this.box.getBoundingClientRect();
        // The font comes in several widths. Use the one that fills the space best.
        const best = Engraving.WIDTHS.map(name => {
            ctx.font = Engraving.font(name);
            const size = ctx.measureText(text), left = size.actualBoundingBoxLeft, up = size.actualBoundingBoxAscent;
            const width = left + size.actualBoundingBoxRight, height = up + size.actualBoundingBoxDescent;
            const fit = Math.min(box.width / width, box.height / height) * s;
            return { name, left, up, width, height, fit, area: width * height * fit * fit };
        }).reduce((a, b) => b.area > a.area ? b : a);
        ctx.font = Engraving.font(best.name);
        const toRight = Number(getComputedStyle(this.box).getPropertyValue('--align'));
        ctx.setTransform(best.fit, 0, 0, best.fit,
            (box.left - card.left) * s + (box.width * s - best.width * best.fit) * toRight + best.left * best.fit,
            (box.top - card.top + box.height / 2) * s - best.height * best.fit / 2 + best.up * best.fit);
        ctx.fillText(text, 0, 0);
        const pixels = ctx.getImageData(0, 0, w, h).data, radius = Math.max(1, Math.round(this.gap * s / 2));
        let heights = new Float32Array(w * h);
        for (let i = 0; i < heights.length; i++) heights[i] = pixels[i * 4 + 3] / 255;
        for (let pass = 0; pass < 2; pass++) heights = Engraving.blur(Engraving.blur(heights, w, h, radius, 1, w), w, h, radius, w, 1);
        return heights;
    }

    /** Averages each point with its neighbours, along rows (step 1) or down columns (step = row length). */
    static blur(source, w, h, radius, step, nextLine) {
        const result = new Float32Array(source.length), length = step === 1 ? w : h, lines = step === 1 ? h : w, span = radius * 2 + 1;
        for (let line = 0; line < lines; line++) {
            const start = line * nextLine;
            let sum = 0;
            for (let i = -radius; i < length; i++) {
                if (i + radius < length) sum += source[start + (i + radius) * step];
                if (i - radius - 1 >= 0) sum -= source[start + (i - radius - 1) * step];
                if (i >= 0) result[start + i * step] = sum / span;
            }
        }
        return result;
    }

    /** Sets the height of every point right now, part way between the previous number and this one. */
    raise() {
        const { number, previous, columns, rows } = this, t = this.ease(this.blend);
        const heights = this.heights = t < 1 ? number.map((height, i) => previous[i] * (1 - t) + height * t) : number;
        // Only this part of the card needs detailed lines
        let left = columns, right = 0, top = rows, bottom = 0;
        for (let y = 0, i = 0; y < rows; y++) {
            for (let x = 0; x < columns; x++, i++) {
                if (heights[i] < 0.01) continue;
                if (x < left) left = x;
                if (x > right) right = x;
                if (y < top) top = y;
                bottom = y;
            }
        }
        this.bounds = { left: left / this.scale, right: right / this.scale, top: top / this.scale, bottom: bottom / this.scale };
    }

    ease(t) {
        return t < 0.5 ? 4 * t * t * t : 1 - (2 - 2 * t) ** 3 / 2;
    }

    heightAt(x, y) {
        const { heights, columns } = this, px = x * this.scale, py = y * this.scale, ix = Math.floor(px), iy = Math.floor(py);
        if (ix < 0 || iy < 0 || ix >= columns - 1 || iy >= this.rows - 1) return 0;
        const fx = px - ix, fy = py - iy, i = iy * columns + ix;
        return (heights[i] * (1 - fx) + heights[i + 1] * fx) * (1 - fy) + (heights[i + columns] * (1 - fx) + heights[i + columns + 1] * fx) * fy;
    }

    draw() {
        const { ctx, w, h, gap, phase } = this, cos = Math.cos(Engraving.ANGLE), sin = Math.sin(Engraving.ANGLE);
        const shown = this.ease(this.shown), swell = gap * 0.28, relief = gap * 1.1, margin = gap * 3;
        const step = Math.min(5, gap * 0.7), stride = step * 4;  // px between points on a line, near the number and elsewhere
        const left = this.bounds.left - stride, right = this.bounds.right + stride, top = this.bounds.top - stride, bottom = this.bounds.bottom + stride;
        const thin = new Path2D(), thick = new Path2D(), lower = [];
        // u runs along the lines, v across them
        const corners = [[0, 0], [w, 0], [0, h], [w, h]], us = corners.map(([x, y]) => x * cos + y * sin), vs = corners.map(([x, y]) => y * cos - x * sin);
        const uMin = Math.min(...us) - margin, uMax = Math.max(...us) + margin, vMax = Math.max(...vs) + margin;
        for (let v = Math.min(...vs) - margin, row = 0; v < vMax; v += gap, row++) {
            let drawing = false;
            for (let u = uMin; u <= uMax;) {
                const x0 = u * cos - v * sin, y0 = u * sin + v * cos, near = x0 > left && x0 < right && y0 > top && y0 < bottom;
                const height = near ? this.heightAt(x0, y0) * shown : 0;
                if (x0 > -margin && x0 < w + margin && y0 > -margin && y0 < h + margin) {
                    const wave = swell * (Math.sin(u * 0.0105 + row * 0.17 + phase) + 0.6 * Math.sin(u * 0.021 - row * 0.11 + phase * 1.6));
                    const lift = wave - height * relief, x = x0 - lift * sin, y = y0 + lift * cos;
                    if (drawing) thin.lineTo(x, y);
                    else thin.moveTo(x, y);
                    drawing = true;
                    if (height > 0.03) {
                        // The upper edge goes straight into the path. The lower edge waits until the thick part ends.
                        const half = height * gap * 0.37;
                        if (lower.length) thick.lineTo(x + half * sin, y - half * cos);
                        else thick.moveTo(x + half * sin, y - half * cos);
                        lower.push(x - half * sin, y + half * cos);
                    } else if (lower.length) Engraving.close(thick, lower);
                } else drawing = false;
                u += near ? step : stride;
            }
            if (lower.length) Engraving.close(thick, lower);
        }
        ctx.clearRect(0, 0, w, h);
        ctx.strokeStyle = this.line;
        ctx.lineWidth = Math.max(0.75, gap / 9);
        ctx.stroke(thin);
        ctx.fillStyle = this.ink;
        ctx.fill(thick);
    }

    /** Runs the path back along its lower edge, and empties the list for the next one. */
    static close(path, lower) {
        for (let i = lower.length - 2; i >= 0; i -= 2) path.lineTo(lower[i], lower[i + 1]);
        path.closePath();
        lower.length = 0;
    }

    start() {
        if (this.frame || !this.ready || !this.number) return;
        let last = performance.now();
        const next = now => {
            const seconds = Math.min((now - last) / 1000, 0.05), goal = this.busy ? 0.35 : 1, move = seconds / 1.1;
            last = now;
            this.shown = this.still ? goal : this.shown < goal ? Math.min(goal, this.shown + move) : Math.max(goal, this.shown - move);
            if (this.busy) this.phase += seconds * 2.4;
            if (this.blend < 1) {
                this.blend = Math.min(1, this.blend + seconds / 0.7);
                this.raise();
            }
            this.draw();
            this.frame = this.busy || this.shown !== goal || this.blend < 1 ? requestAnimationFrame(next) : 0;
        };
        this.frame = requestAnimationFrame(next);
    }
}
