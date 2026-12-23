// Called by backend/infrastructure/live.py: reads {db, sql, params} and prints the sealed query as JSON.
import { readFileSync } from "node:fs";
import { createRealtime, rawSql } from "@neon/realtime/server";

const { db, sql, params } = JSON.parse(readFileSync(0, "utf8"));
const realtime = createRealtime({ secret: process.env.NEON_REALTIME_SECRET, db });
process.stdout.write(JSON.stringify(await realtime.seal({ query: rawSql(sql, params) })));
