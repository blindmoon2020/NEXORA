export default {
  async fetch() {
    return new Response("NEXORA Local R2 test worker\n", {
      headers: { "content-type": "text/plain; charset=utf-8" },
    });
  },
};
