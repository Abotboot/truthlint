import express from "express";
import { z } from "zod";
import axios from "axios";
import { ordersRouter } from "./routes/orders";

const app = express();
const port = process.env.PORT || 3000;
const stripeKey = process.env.STRIPE_SECRET_KEY;
const { WEBHOOK_SECRET, QUEUE_URL } = process.env;

const Config = z.object({ stripeKey: z.string() });
Config.parse({ stripeKey });

app.use("/orders", ordersRouter);
app.get("/health", async (_req, res) => {
  await axios.get(QUEUE_URL ?? "http://localhost:9999");
  res.json({ ok: true, webhook: Boolean(WEBHOOK_SECRET) });
});
app.listen(port);
