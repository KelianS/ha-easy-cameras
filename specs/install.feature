Feature: Install Easy Cameras
  One confirmation on Home Assistant's own screen, nothing to fill in.

  Scenario: Installing Easy Cameras
    When I add Easy Cameras and confirm
    Then Easy Cameras is installed and running

  Scenario: Installing it a second time
    Given Easy Cameras is installed
    When I add Easy Cameras again
    Then Home Assistant says it is already installed
