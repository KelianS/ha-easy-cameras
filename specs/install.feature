Feature: Install Easy Cameras

  Scenario: First time
    When I add Easy Cameras
    Then Home Assistant only asks to confirm
    When I confirm
    Then Home Assistant offers the Cameras page among its dashboards
    And Easy Cameras looks for my first camera

  Scenario: Add the Cameras page
    Given Easy Cameras is installed
    When I add the camera "Front door"
    Then I am told how to add the Cameras page
    When I add it from Home Assistant's dashboards
    Then "Front door" is on the Cameras page
    And I am no longer told to add it

  Scenario: Second time
    Given Easy Cameras is installed
    When I add Easy Cameras
    Then Home Assistant says it is already installed

  Scenario: Uninstall
    Given Easy Cameras is installed
    When I add the camera "Front door"
    And I uninstall Easy Cameras
    Then Home Assistant no longer offers the Cameras page
    And Home Assistant has my camera only once
