Feature: Every day, from the Cameras page

  Background:
    Given Easy Cameras is installed

  Scenario: Turn the camera
    When I add the camera "Front door"
    And I press the left arrow under its picture
    Then the camera is asked to turn left

  Scenario: A camera that cannot turn
    When I add a camera that cannot turn
    Then it has no arrows on the Cameras page

  Scenario: Someone who is not an administrator
    When I add the camera "Front door"
    And I connect Frigate to Home Assistant
    And someone who is not an administrator opens the Cameras page
    Then they see "Front door", and can turn it
    But nothing lets them add a camera, or send it to Frigate
