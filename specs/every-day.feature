Feature: Every day, from the Cameras page

  Background:
    Given Easy Cameras is installed
    And the Cameras page is in my menu

  Scenario: At a glance
    When I add the camera "Front door"
    Then the Cameras page shows "Front door" with its live picture, and a camera has nothing to press but itself

  Scenario: In my own language
    Given Home Assistant speaks French, and I chose English for myself
    When I add the camera "Front door"
    Then the Cameras page speaks to me in English

  Scenario: Open a camera
    When I add the camera "Front door"
    And I press "Front door" on the Cameras page
    Then I see "Front door" alone, with its arrows

  Scenario: Turn the camera one step
    When I add the camera "Front door"
    And I press the left arrow in its view
    Then the camera turns left, and stops by itself

  Scenario: Hold an arrow
    When I add the camera "Front door"
    And I hold the left arrow in its view
    Then the camera turns step after step
    When I let go
    Then it stops

  Scenario: Look closer
    When I add the camera "Front door"
    And I zoom into its live picture
    Then I see a part of it larger, and can move it
    When I press twice
    Then I see the whole picture again

  Scenario: A camera that Frigate does not have
    When I add the camera "Front door"
    And I open its detections
    Then I am told what Frigate would add

  Scenario: A camera that cannot turn
    When I add a camera that cannot turn
    Then it has no arrows in its view

  Scenario: A camera that does not answer every question
    When I add a camera that does not answer every question
    Then it has no arrows in its view
    When I let Easy Cameras ask it again
    Then I am told that it still does not answer
    When the camera answers every question
    And I let Easy Cameras ask it again
    And I press the left arrow in its view
    Then the camera turns left, and stops by itself

  Scenario: Someone who is not an administrator
    When I add the camera "Front door"
    And I connect Frigate to Home Assistant
    And someone who is not an administrator opens the Cameras page
    Then they see "Front door", and can turn it
    But nothing lets them add a camera, or record it with Frigate
