// Runs only inside the guard's isolated Node test process. Do not record operands.
import {beforeEach, afterEach} from 'node:test';

const tag = new URL(import.meta.url).searchParams.get('tag');
const receipts = new WeakMap();
beforeEach(t => {
  const calls = [];
  receipts.set(t, calls);
  // Node binds t.plan when its lazy assertion object is first accessed.
  const getter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(t), 'assert')?.get;
  if (typeof getter !== 'function') return;
  Object.defineProperty(t, 'assert', {configurable: true, get() {
    const api = getter.call(t);
    Object.defineProperty(t, 'assert', {value: api});
    instrument(api, calls);
    return api;
  }});
});
function instrument(api, calls) {
  for (const method of Object.keys(api)) {
    const check = api[method];
    if (typeof check !== 'function') continue;
    api[method] = function (...args) {
      const call = {method, state: 'PENDING'};
      calls.push(call);
      const receiver = this === undefined ? api : this;
      try {
        const result = check.apply(receiver, args);
        if (result && typeof result.then === 'function') {
          return result.then(value => {
            call.state = 'PASS';
            return value;
          }, error => {
            call.state = 'FAIL';
            throw error;
          });
        }
        call.state = 'PASS';
        return result;
      } catch (error) {
        call.state = 'FAIL';
        throw error;
      }
    };
  }
}
afterEach(t => {
  const calls = receipts.get(t);
  if (calls !== undefined) {
    t.diagnostic(tag + JSON.stringify({name: t.name, calls}));
  }
});
