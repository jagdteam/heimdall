/** Bounded queue that drops the oldest items when full. */
export class LatestQueue<T> {
  private items: T[] = [];

  /** The queue holds at most max items; max must be an integer of at least 1. */
  constructor(private readonly max: number) {
    if (!Number.isInteger(max) || max < 1) throw new Error("max must be an integer >= 1");
  }

  /** Returns how many old items were dropped to make room. */
  push(x: T): number {
    this.items.push(x);
    const dropped = Math.max(0, this.items.length - this.max);
    if (dropped > 0) this.items.splice(0, dropped);
    return dropped;
  }

  /** Remove and return the oldest item, or undefined when empty. */
  shift(): T | undefined {
    return this.items.shift();
  }

  /** How many frames are waiting. */
  get size(): number {
    return this.items.length;
  }
}
