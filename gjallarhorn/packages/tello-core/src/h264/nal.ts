/** NAL unit type: low 5 bits of the first byte. */
export function nalType(nal: Uint8Array): number {
  return (nal[0] ?? 0) & 0x1f;
}

/**
 * Incremental Annex-B splitter. Feed it arbitrary chunks (datagrams); it
 * returns each NAL unit (without start code) once the next start code shows
 * that it is complete. The last NAL is held until flush().
 */
export class NalSplitter {
  private buf = new Uint8Array(0);
  /** Index in buf where the open NAL's payload begins; -1 = no start code seen yet. */
  private start = -1;
  /** Next index to look for a start code at. */
  private scan = 0;

  /** Add bytes from the stream and return the NAL units that are now complete. */
  push(chunk: Uint8Array): Uint8Array[] {
    const joined = new Uint8Array(this.buf.length + chunk.length);
    joined.set(this.buf, 0);
    joined.set(chunk, this.buf.length);
    this.buf = joined;

    const buf = this.buf;
    const out: Uint8Array[] = [];
    let i = this.scan;
    while (i + 2 < buf.length) {
      if (buf[i] === 0 && buf[i + 1] === 0 && buf[i + 2] === 1) {
        if (this.start >= 0) {
          const nal = this.take(buf, this.start, i);
          if (nal) out.push(nal);
        }
        this.start = i + 3;
        i += 3;
      } else {
        i++;
      }
    }

    // Keep only what can still matter: the open NAL, or the last 2 bytes
    // (they may be the beginning of a start code).
    const keepFrom = this.start >= 0 ? this.start : Math.max(0, buf.length - 2);
    this.buf = buf.slice(keepFrom);
    if (this.start >= 0) this.start = 0;
    this.scan = Math.max(0, this.buf.length - 2);
    return out;
  }

  /** Return the NAL unit that was still open (if any) and reset the splitter. */
  flush(): Uint8Array[] {
    const out: Uint8Array[] = [];
    if (this.start >= 0) {
      const nal = this.take(this.buf, this.start, this.buf.length);
      if (nal) out.push(nal);
    }
    this.buf = new Uint8Array(0);
    this.start = -1;
    this.scan = 0;
    return out;
  }

  /** Copy buf[start,end) minus trailing zero bytes (they belong to the next start code). */
  private take(buf: Uint8Array, start: number, end: number): Uint8Array | null {
    while (end > start && buf[end - 1] === 0) end--;
    return end > start ? buf.slice(start, end) : null;
  }
}
