Feature: Install Easy Cameras

  Scenario: First time
    When I add Easy Cameras
    Then Home Assistant only asks to confirm
    When I confirm
    Then Easy Cameras is running

  Scenario: Second time
    Given Easy Cameras is installed
    When I add Easy Cameras
    Then Home Assistant says it is already installed
