Feature: Frigate, for those who use it

  Background:
    Given Easy Cameras is installed
    And Frigate is connected to Home Assistant

  Scenario: Add a camera
    When I add the camera "Front door"
    Then Frigate looks for people in the small picture of "Front door"
    And Home Assistant shows "Front door" only once
    And its live video plays

  Scenario: Frigate already has it
    Given Frigate already has my camera
    When I add the camera "Front door"
    Then Frigate has my camera only once
    And "Front door" is on the Cameras page

  Scenario: Another camera has the same name
    Given Frigate already has another camera called "Front door"
    When I add the camera "Front door"
    Then Frigate has both

  Scenario: Frigate does not answer
    Given Frigate does not answer
    When I add the camera "Front door"
    Then I am told that Frigate did not take it
    When I go on without Frigate
    Then "Front door" is on the Cameras page

  Scenario: Remove a camera
    When I add the camera "Front door"
    And I remove "Front door"
    Then Frigate no longer has it

  Scenario: Remove one that Frigate already had
    Given Frigate already has my camera
    When I add the camera "Front door"
    And I remove "Front door"
    Then Frigate has my camera only once

  Scenario: Remove a camera while Frigate does not answer
    When I add the camera "Front door"
    And Frigate does not answer
    And I remove "Front door"
    Then I am told that Frigate still has it
