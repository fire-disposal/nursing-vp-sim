import { Box, Group, Paper, SimpleGrid, Stack, Text, ThemeIcon, Title } from "@mantine/core";
import { useEffect, useRef } from "react";
import ConversationSnippets from "../components/ConversationSnippets";
import EmotionMatrix from "../components/EmotionMatrix";
import FeatureFull from "../components/layouts/FeatureFull";
import FeatureSplit from "../components/layouts/FeatureSplit";
import ProcessPipeline from "../components/ProcessPipeline";
import ScoreStream from "../components/ScoreStream";
import SectionHeading from "../components/SectionHeading";
import VoicePlayback from "../components/VoicePlayback";
import { HIGHLIGHTS, type Highlight } from "../data";
import { ensureGsap, prefersReducedMotion } from "../gsap";


function visualFor(h: Highlight) {
	if (h.id === "engine") return <ProcessPipeline />;
	if (h.id === "patient") return <ConversationSnippets />;
	if (h.id === "emotion") return <EmotionMatrix />;
	if (h.id === "scoring") return <ScoreStream />;
	if (h.id === "voice") return <VoicePlayback />;

	return null;
}

function StickyHighlight({ h }: { h: Highlight }) {
	const root = useRef<HTMLDivElement>(null);
	const card = useRef<HTMLDivElement>(null);

	useEffect(() => {
		if (prefersReducedMotion() || !root.current) return;
		const { gsap } = ensureGsap();
		const ctx = gsap.context(() => {
			const mm = gsap.matchMedia();
			mm.add("(min-width: 768px)", () => {
				gsap.fromTo(
					card.current,
					{ y: 50, opacity: 0.9 },
					{
						y: 0,
						opacity: 1,
						ease: "power2.out",
						scrollTrigger: {
							trigger: root.current,
							start: "top bottom-=100",
							end: "top center",
							scrub: true,
						},
					},
				);
			});
		}, root);
		return () => ctx.revert();
	}, []);

	const Icon = h.icon;
	return (
		<Box ref={root} py="lg">
			<Paper ref={card} withBorder style={{ overflow: "hidden" }} >
				<Stack gap="xl" p={{ base: "lg", md: "xl", lg: "3rem" }}>
					<Group gap={20}>
						<ThemeIcon size={56} radius="md" variant="filled">
							<Icon size={28} strokeWidth={1.5} />
						</ThemeIcon>
						<Title order={3} fw={800} size="2rem">
							{h.title}
						</Title>
					</Group>
					<Text size="lg" c="dimmed" style={{ maxWidth: "55ch" }}>
						{h.body}
					</Text>
					<SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
						{h.points.map((p) => (
							<Group
								key={p}
								gap={12}
								p="md"
								align="flex-start"
								wrap="nowrap"
								style={{
									border: "1px solid var(--mantine-color-default-border)",
									borderRadius: "var(--mantine-radius-md)",
									background: "var(--mantine-color-gray-0)",
								}}
							>
								<Box
									style={{
										marginTop: 7,
										width: 6,
										height: 6,
										borderRadius: "50%",
										background: "var(--mantine-primary-color-6)",
										flexShrink: 0,
									}}
								/>
								<Text size="sm" fw={500}>
									{p}
								</Text>
							</Group>
						))}
					</SimpleGrid>
					<Box pos="relative" mt="md">
						{visualFor(h)}
					</Box>
				</Stack>
			</Paper>
		</Box>
	);
}

export default function Highlights() {
	return (
		<Box mx="auto" px="md" py={48} style={{ maxWidth: "80rem" }}>
			<SectionHeading eyebrow="核心能力" title="六大技术亮点" mb="md" />
			<Stack gap={80}>
				{HIGHLIGHTS.map((h) => {
					if (h.layout === "full")
						return <FeatureFull key={h.id} icon={h.icon} title={h.title} body={h.body} points={h.points} visual={visualFor(h)} />;
					if (h.layout === "split")
						return <FeatureSplit key={h.id} icon={h.icon} title={h.title} body={h.body} points={h.points} visual={visualFor(h)} />;
					if (h.layout === "split-reverse")
						return (
							<FeatureSplit
								key={h.id}
								icon={h.icon}
								title={h.title}
								body={h.body}
								points={h.points}
								reverse
								visual={visualFor(h)}
							/>
						);
					if (h.layout === "sticky") return <StickyHighlight key={h.id} h={h} />;
					return null;
				})}
			</Stack>
		</Box>
	);
}
