import pytest
from mcpfilter.registry.classifier import DomainClassifier
from mcpfilter.core.models import ToolDomain


def test_classify_filesystem_tools():
    classifier = DomainClassifier()
    
    assert classifier.classify("read_file", "Read contents from a file") == ToolDomain.FILESYSTEM
    assert classifier.classify("write_file", "Write content to a file") == ToolDomain.FILESYSTEM
    assert classifier.classify("list_directory", "List files in a directory") == ToolDomain.FILESYSTEM


def test_classify_version_control():
    classifier = DomainClassifier()
    
    assert classifier.classify("create_branch", "Create a new git branch") == ToolDomain.VERSION_CONTROL
    assert classifier.classify("commit", "Commit changes to git") == ToolDomain.VERSION_CONTROL
    assert classifier.classify("create_pull_request", "Create a pull request on GitHub") == ToolDomain.VERSION_CONTROL


def test_classify_code_execution():
    classifier = DomainClassifier()
    
    assert classifier.classify("run_command", "Execute a shell command") == ToolDomain.CODE_EXECUTION
    assert classifier.classify("execute_script", "Run a Python script") == ToolDomain.CODE_EXECUTION


def test_classify_testing():
    classifier = DomainClassifier()
    
    assert classifier.classify("run_tests", "Run the test suite") == ToolDomain.TESTING
    assert classifier.classify("check_coverage", "Check test coverage") == ToolDomain.TESTING


def test_classify_database():
    classifier = DomainClassifier()
    
    assert classifier.classify("run_query", "Execute a SQL query") == ToolDomain.DATABASE
    assert classifier.classify("list_tables", "List database tables") == ToolDomain.DATABASE


def test_classify_ci_cd():
    classifier = DomainClassifier()
    
    assert classifier.classify("trigger_build", "Trigger a CI build") == ToolDomain.CI_CD
    assert classifier.classify("deploy", "Deploy to production") == ToolDomain.CI_CD


def test_classify_unknown_defaults_to_filesystem():
    classifier = DomainClassifier()
    
    assert classifier.classify("do_something", None) == ToolDomain.FILESYSTEM
    assert classifier.classify("xyz123", "some random tool") == ToolDomain.FILESYSTEM


def test_classify_batch():
    classifier = DomainClassifier()
    
    tools = [
        {"name": "read_file", "description": "Read a file"},
        {"name": "commit", "description": "Commit changes"},
        {"name": "run_tests", "description": "Run tests"},
    ]
    
    results = classifier.classify_batch(tools)
    
    assert results["read_file"] == ToolDomain.FILESYSTEM
    assert results["commit"] == ToolDomain.VERSION_CONTROL
    assert results["run_tests"] == ToolDomain.TESTING