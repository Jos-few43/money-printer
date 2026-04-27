#!/usr/bin/env python3
"""
CrewAI crew runner for money-printer trading system.

This script initializes and runs a CrewAI crew with specialized agents
to complete tasks in the money-printer repository.

Usage:
    python crew_runner.py --task monitoring_dashboard
    python crew_runner.py --priority high
    python crew_runner.py --all
"""

import os
import sys
import json
import argparse
from pathlib import Path

# Add crewai_agents to path
sys.path.insert(0, str(Path(__file__).parent))

try:
    from crewai import Agent, Task, Crew, Process
    from crewai_tools import FileReadTool, FileWriteTool

    CREWAI_AVAILABLE = True
except ImportError:
    CREWAI_AVAILABLE = False
    print(
        "CrewAI not installed. Install with: pip install crewai crewai-tools"
    )
    sys.exit(1)

from config import (
    AGENTS,
    TASKS,
    get_agent,
    get_task,
    get_tasks_by_priority,
    get_execution_order,
)


def create_crewai_agent(agent_config) -> Agent:
    """Create a CrewAI Agent from configuration"""
    return Agent(
        role=agent_config.role,
        goal=agent_config.goal,
        backstory=agent_config.backstory,
        tools=[FileReadTool(), FileWriteTool()],
        allow_delegation=agent_config.allow_delegation,
        verbose=agent_config.verbose,
    )


def create_crewai_task(task_config, agent: Agent) -> Task:
    """Create a CrewAI Task from configuration"""
    return Task(
        description=task_config.description,
        expected_output=task_config.expected_output,
        agent=agent,
    )


def run_single_task(task_name: str, work_dir: str = None):
    """Run a single task by name"""
    task_config = get_task(task_name)
    if not task_config:
        print(f"Task '{task_name}' not found")
        print(f"Available tasks: {[t.name for t in TASKS]}")
        return False

    agent_config = get_agent(task_config.agent)
    if not agent_config:
        print(f"Agent '{task_config.agent}' not found")
        return False

    print(f"\n{'=' * 60}")
    print(f"Running task: {task_name}")
    print(f"Agent: {agent_config.name}")
    print(f"Priority: {task_config.priority}")
    print(f"{'=' * 60}\n")

    agent = create_crewai_agent(agent_config)
    task = create_crewai_task(task_config, agent)

    crew = Crew(
        agents=[agent], tasks=[task], process=Process.sequential, verbose=True
    )

    result = crew.kickoff()

    print(f"\n{'=' * 60}")
    print(f"Task completed: {task_name}")
    print(f"Result: {result}")
    print(f"{'=' * 60}\n")

    return True


def run_by_priority(priority: str, work_dir: str = None):
    """Run all tasks with a given priority"""
    tasks = get_tasks_by_priority(priority)
    if not tasks:
        print(f"No tasks found with priority '{priority}'")
        return False

    print(f"\nRunning {len(tasks)} tasks with priority '{priority}'")

    for task_config in tasks:
        run_single_task(task_config.name, work_dir)

    return True


def run_all_tasks(work_dir: str = None):
    """Run all tasks in priority order"""
    tasks = get_execution_order()

    print(f"\nRunning all {len(tasks)} tasks in priority order")
    print("Order:")
    for i, task in enumerate(tasks, 1):
        print(f"  {i}. [{task.priority.upper()}] {task.name}")

    for task_config in tasks:
        success = run_single_task(task_config.name, work_dir)
        if not success:
            print(f"Failed to run task: {task_config.name}")
            continue

    return True


def list_tasks():
    """List all available tasks"""
    print("\nAvailable Tasks:")
    print("-" * 80)

    for priority in ["high", "medium", "low"]:
        tasks = get_tasks_by_priority(priority)
        if tasks:
            print(f"\n{priority.upper()} Priority:")
            for task in tasks:
                agent_name = AGENTS.get(task.agent, task.agent)
                print(f"  - {task.name}")
                print(f"    Agent: {agent_name}")
                print(f"    Output: {task.expected_output[:60]}...")

    print("\n" + "-" * 80)
    print(f"\nTotal: {len(TASKS)} tasks")


def export_task_list(output_file: str = "crewai_tasks.json"):
    """Export task list to JSON for external use"""
    task_list = []
    for task in TASKS:
        task_list.append(
            {
                "name": task.name,
                "description": task.description.strip(),
                "expected_output": task.expected_output,
                "agent": task.agent,
                "priority": task.priority,
                "dependencies": task.dependencies or [],
            }
        )

    with open(output_file, "w") as f:
        json.dump(task_list, f, indent=2)

    print(f"Exported {len(task_list)} tasks to {output_file}")


def main():
    parser = argparse.ArgumentParser(
        description="CrewAI crew runner for money-printer trading system"
    )
    parser.add_argument("--task", type=str, help="Run a specific task by name")
    parser.add_argument(
        "--priority",
        type=str,
        choices=["high", "medium", "low"],
        help="Run all tasks with a given priority",
    )
    parser.add_argument(
        "--all", action="store_true", help="Run all tasks in priority order"
    )
    parser.add_argument(
        "--list", action="store_true", help="List all available tasks"
    )
    parser.add_argument(
        "--export",
        type=str,
        metavar="FILE",
        help="Export task list to JSON file",
    )
    parser.add_argument(
        "--work-dir",
        type=str,
        default=os.path.expanduser("~/PROJECTz/money-printer"),
        help="Working directory for the crew",
    )

    args = parser.parse_args()

    os.chdir(args.work_dir)

    if args.list:
        list_tasks()
    elif args.export:
        export_task_list(args.export)
    elif args.task:
        run_single_task(args.task, args.work_dir)
    elif args.priority:
        run_by_priority(args.priority, args.work_dir)
    elif args.all:
        run_all_tasks(args.work_dir)
    else:
        parser.print_help()
        print("\n\nUse --list to see available tasks")


if __name__ == "__main__":
    main()
