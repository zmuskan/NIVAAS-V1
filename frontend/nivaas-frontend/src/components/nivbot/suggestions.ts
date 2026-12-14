import type { NivBotResponse } from "@/lib/api";

/** Opening questions for the page the user is on. */
export function starterQuestions(locality?: string, compare: string[] = []): string[] {
    if (locality) {
        return [
            `What is the rent in ${locality}?`,
            `How far is the nearest metro from ${locality}?`,
            `Strengths and weaknesses of ${locality}`,
            `Why is ${locality} ranked where it is?`,
        ];
    }
    if (compare.length >= 2) {
        const pair = `${compare[0]} and ${compare[1]}`;
        return [
            `Compare ${pair}`,
            `Why is ${compare[0]} ranked above ${compare[1]}?`,
            `Which of ${pair} has more mapped hospitals nearby?`,
        ];
    }
    return [
        "Which localities have the best metro access?",
        "Find affordable localities with hospitals and groceries nearby",
        "Compare HSR Layout and Koramangala",
        "How is the NIVAAS score calculated?",
    ];
}

/** Follow-ups that build on the last answer; NivBot keeps the context between turns. */
export function followUps(response: NivBotResponse): string[] {
    const places = response.localities;
    switch (response.intent) {
        case "comparison":
            return ["Which has lower rent?", "What about hospitals?", "Give me the final comparison"];
        case "locality_overview":
            return places.length === 1
                ? ["What about metro access?", "Why is it ranked there?", "What about parks?"]
                : [];
        case "ranking":
            return ["What about parks?", "Which localities have the least metro access?"];
        case "recommendation":
            return ["Why is the first one ranked first?", "Compare the top two"];
        case "ranking_explanation":
            return places.length >= 2 ? ["Give me the final comparison"] : [];
        case "methodology":
            return ["Which localities have the highest NIVAAS score?"];
        default:
            return [];
    }
}
