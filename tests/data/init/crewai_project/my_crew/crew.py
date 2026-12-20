from crewai import Agent, Crew, Task
from crewai.project import CrewBase, agent, crew, task


@CrewBase
class ResearchCrew:
    @agent
    def researcher(self) -> Agent:
        return Agent(role="researcher", goal="find facts", backstory="curious")

    @task
    def research_task(self) -> Task:
        return Task(description="Research {topic}", expected_output="notes", agent=self.researcher())

    @crew
    def crew(self) -> Crew:
        return Crew(agents=self.agents, tasks=self.tasks)
