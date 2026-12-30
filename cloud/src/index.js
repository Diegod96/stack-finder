// What Cloudflare runs. It is open: for calls that pass admit.js, the alarm and the daily job.
import { DurableObject, WorkerEntrypoint } from "cloudflare:workers";
import { approved } from "./approved.js";
import { create } from "./worker.js";

const { handlers, ...classes } = create(DurableObject, WorkerEntrypoint, { open: true, periods: approved });

export const { Api, Reader, ReaderGateway } = classes;
export default handlers;
