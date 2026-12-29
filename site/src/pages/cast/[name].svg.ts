import type { APIRoute } from "astro";
import { figure } from "@/season2/figures.mjs";
import { CHARACTERS, MACHINES } from "@/season2/people";

export const prerender = true;
export const getStaticPaths = () => [
  ...CHARACTERS.flatMap((c) => ["calm", "win", "lose"].map((m) => ({ params: { name: `${c}-${m}` }, props: { id: c, mood: m } }))),
  ...MACHINES.map((m) => ({ params: { name: m }, props: { id: m, mood: "calm" } })),
];
export const GET: APIRoute = ({ props }) =>
  new Response(figure(props.id, { mood: props.mood }).replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" '), { headers: { "content-type": "image/svg+xml" } });
