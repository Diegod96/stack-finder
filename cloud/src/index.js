// What Cloudflare runs. It is shut: no visit, alarm or daily job can start a container.
// Only a change to this file opens it. No setting, header or request can.
import { DurableObject, WorkerEntrypoint } from "cloudflare:workers";
import { create } from "./worker.js";

const { handlers, ...classes } = create(DurableObject, WorkerEntrypoint, { open: false });

export const { Api, Reader, ReaderGateway } = classes;
export default handlers;
