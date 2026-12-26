// The reminder card, an omp extension (auto-omp.sh loads it when AUTO_OMP_REMIND is set). A session has
// the card in its goal, and omp sends the goal again only when the agent ends its turn; in a long turn
// the habits on the card fade. So every OMP_REMIND_EVERY tool results the card comes along with the next
// one, beside the tool's output: nothing is interrupted and no turn is added.
import { readFileSync } from "node:fs";
import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";

export default function remind(pi: ExtensionAPI): void {
	const card = readFileSync(process.env.OMP_REMIND_CARD!, "utf8").trim();
	const every = Number(process.env.OMP_REMIND_EVERY);
	let results = 0;
	pi.on("agent_start", () => {
		results = 0; // the goal, which ends with the card, has just been sent
	});
	pi.on("tool_result", () => {
		if (++results < every) return;
		results = 0;
		return { additionalContext: `<reminder>\n${card}\n</reminder>` };
	});
}
